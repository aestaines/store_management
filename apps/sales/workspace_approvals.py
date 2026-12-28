"""Branch approval workflow, authorized independently from global Django permissions."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.cache import add_never_cache_headers

from apps.audit_logs import services as audit
from apps.core.action_registry import SALES, action_for
from apps.core.combined_authorization import resolve_combined_actions
from apps.core.forms import BootstrapFormMixin
from apps.core.operational_workspace import require_operational_workspace
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.core.store_sales import enabled, synchronized, visible
from apps.core.utils import paginate
from apps.stores import regulatory_services as lifecycle
from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import BusinessEntity, POSTerminal, RegulatoryApproval, Store
from .invoice_series_forms import InvoiceSeriesForm
from .invoice_series_services import _save_draft
from .models import InvoiceSeries

LIST = "sales:approvals"
PAGE = "sales.regulatory"
OWNER_ACTIONS = {"activate", "deactivate", "revoke"}
REVIEW = {"verify", "reject"}
OPEN = {"draft", "pending"}


def records(scope, owner):
    branch = scope.branch_id
    allowed = Q(scope="branch", store_id=branch, terminal=None) | Q(
        scope="terminal", store_id=branch, terminal__store_id=branch)
    if owner:
        allowed |= Q(scope="taxpayer", store=None, terminal=None)
    return RegulatoryApproval.objects.filter(allowed, business_entity_id=scope.business_id)


def eligible(rows):
    today = timezone.localdate()
    return rows.filter(status="verified", is_active=True).filter(
        Q(valid_from=None) | Q(valid_from__lte=today),
        Q(valid_until=None) | Q(valid_until__gte=today),
        Q(terminal=None) | Q(terminal__is_active=True),
    )


def contracts(code):
    return tuple(action_for(SALES, "regulatory", name) for name in
                 (("view",) if code == "view" else ("view", code)))


class ApprovalForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = RegulatoryApproval
        fields = ("scope", "terminal", "approval_type", "reference_number", "issued_on", "valid_from",
                  "valid_until", "document_reference")
        widgets = {key: forms.DateInput(attrs={"type": "date"}) for key in ("issued_on", "valid_from", "valid_until")}

    def __init__(self, *args, owner, branch, **kwargs):
        self.branch = branch
        super().__init__(*args, **kwargs)
        if not owner and not self.instance.pk:
            self.initial["scope"] = "branch"
        self.fields["scope"].choices = [(k, v) for k, v in RegulatoryApproval.Scope.choices if owner or k != "taxpayer"]
        self.fields["scope"].help_text = "Choose POS terminal for one register or Branch for the entire branch."
        self.fields["terminal"].label = "POS terminal"
        self.fields["terminal"].help_text = "Required only for POS terminal scope."
        self.fields["terminal"].queryset = POSTerminal.objects.filter(store=branch, is_active=True).select_related("store")
        for name in ("reference_number", "document_reference"):
            self.fields[name].required = True

    def clean(self):
        data = super().clean()
        self.instance.store = self.branch if data.get("scope") in {"branch", "terminal"} else None
        if data.get("scope") == "terminal" and not data.get("terminal"):
            self.add_error("terminal", "Choose a terminal at this branch.")
        if data.get("scope") != "terminal" and data.get("terminal"):
            self.add_error("terminal", "Choose POS terminal under Scope to use this register, or leave the terminal blank.")
        return data


def may_review(row, user, owner):
    return row.status in OPEN and (owner or (row.prepared_by_id and row.prepared_by_id != user.pk))


def change(request, row, action, owner, linked):
    notes = request.POST.get("notes", "").strip()
    if len(notes) > 1000:
        raise ValidationError("Use at most 1,000 characters.")
    args = dict(approval=row, user=request.user, request=request)
    if action in REVIEW:
        if not may_review(row, request.user, owner):
            raise PermissionDenied
        if action == "verify":
            if row.prepared_by_id in (None, request.user.pk) and not notes:
                raise ValidationError("Record the owner's evidence check before verifying this submission.")
            lifecycle._verify_regulatory_approval(**args, notes=notes)
        else:
            lifecycle._reject_regulatory_approval(**args, notes=notes)
    elif action == "revoke":
        lifecycle._revoke_regulatory_approval(**args, notes=notes, linked_series=linked)
    else:
        active = action == "activate"
        if row.status != "verified" or row.is_active == active:
            raise PermissionDenied
        lifecycle._set_regulatory_approval_active(**args, active=active, linked_series=linked)


def series_form(request, scope, branch, row):
    form = InvoiceSeriesForm(request.POST if request.method == "POST" else None, user=request.user)
    for name, obj in (("business_entity", branch.business_entity), ("store", branch), ("regulatory_approval", row)):
        field = form.fields[name]
        field.queryset = type(obj).objects.filter(pk=obj.pk)
        field.disabled = True
        form.initial[name] = obj.pk
    form.fields["store"].widget.attrs.pop("data-terminal-options-url", None)
    form.fields["scope"].choices = [(k, v) for k, v in InvoiceSeries.Scope.choices
                                     if k == "terminal" or (k == "branch" and row.scope != "terminal")]
    form.initial.update(scope=row.scope, terminal=row.terminal_id, document_type="sales_invoice")
    form.fields["document_type"].help_text = "Only sales_invoice ranges are used at POS checkout."
    terminals = POSTerminal.objects.filter(store=branch, is_active=True)
    form.fields["terminal"].queryset = terminals.filter(pk=row.terminal_id) if row.terminal_id else terminals
    return form


def listing(request, scope, branch, owner, rows):
    def allowed(code):
        return resolve_combined_actions(actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id,
                                        page_key=PAGE, contracts=contracts(code)).granted

    query = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("status", "")
    if query:
        rows = rows.filter(Q(approval_type__icontains=query) | Q(reference_number__icontains=query))
    if status in RegulatoryApproval.Status.values:
        rows = rows.filter(status=status)
    page, params = paginate(request, rows.select_related("terminal").order_by("-updated_at", "-pk"), per_page=20)
    prepare = allowed("prepare")
    reviews = sorted(code for code in REVIEW if allowed(code))
    drafts = allowed("draft_series")
    valid = set(eligible(rows).filter(pk__in=[row.pk for row in page]).values_list("pk", flat=True))
    for row in page:
        row.can_edit = prepare and row.status in OPEN and (owner or row.prepared_by_id == request.user.pk)
        row.can_draft = drafts and row.pk in valid and row.scope != "taxpayer"
        row.actions = reviews if may_review(row, request.user, owner) else []
        if owner and row.status == "verified":
            row.actions = ["deactivate" if row.is_active else "activate", "revoke"]
    return render(request, "sales/workspace_approvals.html", dict(
        page=page, params=params, branch=branch, revision=scope.revision, prepare=prepare, owner=owner,
        series=owner and visible(request.user, scope, "sales:invoice_series_list"),
        query=query, status=status, statuses=RegulatoryApproval.Status.choices))


@login_required
def dispatch(request, pk=None, action=None):
    scope = current_workspace(request.user, request.session)
    route = request.resolver_match.view_name
    post = request.method == "POST"
    if (not enabled() or not scope or not scope.branch_id or request.method not in {"GET", "HEAD", "POST"}
            or (route == LIST and post) or (route != LIST and request.GET)
            or (pk is not None and not 0 < pk < 2**63)):
        raise PermissionDenied
    if action and (not post or action not in REVIEW | OWNER_ACTIONS):
        raise PermissionDenied
    code = {LIST: "view", "sales:approval_new": "prepare", "sales:approval_edit": "prepare",
            "sales:approval_series": "draft_series", "sales:approval_action": action if action in REVIEW else "view"}[route]
    if post:
        fields = ("notes",) if action else (InvoiceSeriesForm.Meta.fields if code == "draft_series" else ApprovalForm.Meta.fields)
        if (request.POST.getlist("workspace_revision") != [scope.revision]
                or any(len(request.POST.getlist(k)) != 1 for k in request.POST)
                or set(request.POST) - set(fields) - {"csrfmiddlewaretoken", "workspace_revision", "version"}):
            raise PermissionDenied
    with authorized_runtime_transaction(actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id,
                                        page_key=PAGE, contracts=contracts(code)):
        if (not synchronized(LIST) or not synchronized(route)
                or require_operational_workspace(request, revision=scope.revision) != scope):
            raise PermissionDenied
        branch = get_object_or_404(Store.objects.select_related("business_entity"), pk=scope.branch_id,
                                   business_entity_id=scope.business_id, is_active=True)
        owner = branch.business_entity.primary_owner_id == request.user.pk
        if action in OWNER_ACTIONS and not owner:
            raise PermissionDenied
        rows = records(scope, owner)
        if route == LIST:
            response = listing(request, scope, branch, owner, rows)
        else:
            response = edit(request, scope, branch, owner, rows, pk, action, code)
        add_never_cache_headers(response)
        return response


def edit(request, scope, branch, owner, rows, pk, action, code):
    post = request.method == "POST"
    linked = []
    if post:
        BusinessEntity.objects.select_for_update().get(pk=scope.business_id)
        if action in {"revoke", "deactivate"}:
            linked = list(InvoiceSeries.objects.select_for_update().filter(
                business_entity_id=scope.business_id, regulatory_approval_id=pk, status="active").order_by("pk"))
        rows = rows.select_for_update()
    if code == "draft_series":
        rows = eligible(rows).exclude(scope="taxpayer")
    row = get_object_or_404(rows, pk=pk) if pk else RegulatoryApproval(business_entity=branch.business_entity)
    version = row.updated_at.isoformat() if pk else ""
    if post and pk and request.POST.get("version") != version:
        raise PermissionDenied
    if action:
        try:
            change(request, row, action, owner, linked)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Approval updated.")
        return redirect(LIST)
    if code == "draft_series":
        form = series_form(request, scope, branch, row)
        if post and any(name in request.POST and request.POST[name] != str(value) for name, value in (
                ("business_entity", scope.business_id), ("store", branch.pk), ("regulatory_approval", row.pk))):
            raise PermissionDenied
        if post and form.is_valid():
            data = {k: form.cleaned_data[k] for k in form.Meta.fields}
            try:
                _save_draft(user=request.user, data=dict(data, next_number=data["number_start"]), request=request)
            except ValidationError as exc:
                form.add_error(None, " ".join(exc.messages))
            else:
                messages.success(request, "Invoice draft saved for owner review. No numbers were issued.")
                return redirect(LIST)
    else:
        if pk and (row.status not in OPEN or not (owner or row.prepared_by_id == request.user.pk)):
            raise PermissionDenied
        before = audit.snapshot(row, lifecycle.AUDIT_FIELDS) if pk else {}
        form = ApprovalForm(request.POST if post else None, instance=row, branch=branch, owner=owner)
        if post and form.is_valid():
            row.status = "pending"
            row.prepared_by = request.user
            row.save()
            lifecycle._audit(row, request.user, request, before, "Regulatory approval submitted for review")
            return redirect(LIST)
    return render(request, "sales/workspace_approval_form.html", dict(
        form=form, branch=branch, revision=scope.revision, version=version, series=code == "draft_series"))
