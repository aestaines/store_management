"""Invoice series management requires both workspace ownership and the invoice manager permission."""
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.cache import add_never_cache_headers

from apps.core.operational_workspace import require_operational_workspace
from apps.core.route_action_registry import action_for_route
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.core.store_sales import synchronized
from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import BusinessEntity, POSTerminal, RegulatoryApproval, Store
from .invoice_series_forms import InvoiceSeriesForm
from .invoice_series_services import (
    activate_invoice_series, close_invoice_series, create_invoice_series, suspend_invoice_series,
)
from .models import InvoiceSeries

LIST = "sales:invoice_series_list"
CREATE = "sales:invoice_series_create"


def access_status(user, workspace):
    """Explain the same list, draft and lifecycle gates used by the workspace."""
    from apps.core.store_sales import enabled
    from apps.core.combined_authorization import resolve_combined_actions

    if not enabled():
        return False, "Enable ERP_BUSINESS_WORKSPACE_ENABLED and ERP_STORE_SALES_READ_ENABLED."
    if not workspace or not workspace.branch_id:
        return False, "Choose an operational branch in the top bar to check invoice access."
    if not synchronized(LIST):
        return False, "Invoice series is inactive or its page registration is missing. Review prepare_store_sales."
    decision = resolve_combined_actions(
        actor=user, business_id=workspace.business_id, branch_id=workspace.branch_id,
        page_key="settings.invoice_series", contracts=(action_for_route(LIST, "GET"),),
    )
    if not decision.granted:
        return False, "Sales access unavailable · " + decision.reason.replace("_", " ")
    if not synchronized(CREATE):
        return True, "Read only. The invoice setup route needs synchronization."
    if not user.has_perm("accounts.manage_invoice_series"):
        return True, "Read only. Your account needs the Manage invoice series permission (accounts.manage_invoice_series)."
    if not can_create(user, workspace):
        return True, "Read only. Only the primary business owner can manage invoice series."
    if not synchronized(DETAIL) or not synchronized(ACTION):
        return True, "Draft setup available. Synchronize the invoice review and status routes."
    return True, "Management available"


def can_create(user, workspace):
    return (synchronized(LIST) and synchronized(CREATE)
            and user.has_perm("accounts.manage_invoice_series")
            and BusinessEntity.objects.filter(pk=workspace.business_id, primary_owner=user, is_active=True).exists())


def draft(request):
    workspace = current_workspace(request.user, request.session)
    post = request.method == "POST"
    if not workspace or not workspace.branch_id or request.GET:
        raise PermissionDenied
    if post and (request.POST.getlist("workspace_revision") != [workspace.revision]
                 or any(len(request.POST.getlist(k)) != 1 for k in request.POST)
                 or set(request.POST) - set(InvoiceSeriesForm.Meta.fields) - {"csrfmiddlewaretoken", "workspace_revision"}):
        raise PermissionDenied
    with authorized_runtime_transaction(
        actor=request.user, business_id=workspace.business_id, branch_id=workspace.branch_id,
        page_key="settings.invoice_series", contracts=(action_for_route(LIST, "GET"),),
    ):
        if not can_create(request.user, workspace) or require_operational_workspace(
                request, revision=workspace.revision) != workspace:
            raise PermissionDenied
        business, branch = workspace.business_id, workspace.branch_id
        if post and (request.POST.get("business_entity", str(business)) != str(business)
                     or request.POST.get("store", "") not in ("", str(branch))):
            raise PermissionDenied
        form = InvoiceSeriesForm(request.POST if post else None, user=request.user)
        entity = form.fields["business_entity"]
        entity.queryset = BusinessEntity.objects.filter(pk=business)
        entity.disabled = True
        form.initial["business_entity"] = business
        form.fields["store"].queryset = Store.objects.filter(pk=branch, business_entity_id=business, is_active=True)
        form.fields["store"].widget.attrs.pop("data-terminal-options-url", None)
        form.fields["terminal"].queryset = POSTerminal.objects.filter(store_id=branch, is_active=True)
        form.fields["regulatory_approval"].queryset = RegulatoryApproval.objects.filter(
            business_entity_id=business, status=RegulatoryApproval.Status.VERIFIED, is_active=True,
        ).filter(Q(scope="taxpayer", store=None, terminal=None)
                 | Q(scope="branch", store_id=branch, terminal=None)
                 | Q(scope="terminal", store_id=branch, terminal__store_id=branch))
        if post and form.is_valid():
            data = {key: form.cleaned_data[key] for key in form.Meta.fields}
            data["next_number"] = data["number_start"]
            try:
                create_invoice_series(user=request.user, data=data, request=request)
            except ValidationError as exc:
                form.add_error(None, " ".join(exc.messages))
            else:
                messages.success(request, "Draft saved. No invoice numbers were allocated.")
                return redirect(LIST)
        response = render(request, "sales/workspace_invoice_draft.html", {
            "form": form, "revision": workspace.revision,
        })
        add_never_cache_headers(response)
        return response


DETAIL = "sales:invoice_series_detail"
ACTION = "sales:invoice_series_action"
CHANGES = {
    "activate": activate_invoice_series,
    "suspend": suspend_invoice_series,
    "close": close_invoice_series,
}
TRANSITIONS = {
    "draft": ("activate",),
    "active": ("suspend", "close"),
    "suspended": ("close",),
    "exhausted": ("close",),
}


def scoped_series(workspace):
    branch = workspace.branch_id
    return InvoiceSeries.objects.filter(
        business_entity_id=workspace.business_id, regulatory_approval__business_entity_id=workspace.business_id,
    ).filter(
        Q(scope="taxpayer", store=None, terminal=None)
        | Q(scope="branch", store_id=branch, terminal=None)
        | Q(scope="terminal", store_id=branch, terminal__store_id=branch)
    ).filter(
        Q(regulatory_approval__scope="taxpayer", regulatory_approval__store=None, regulatory_approval__terminal=None)
        | Q(regulatory_approval__scope="branch", regulatory_approval__store_id=branch,
            regulatory_approval__terminal=None, store_id=branch)
        | Q(regulatory_approval__scope="terminal", regulatory_approval__store_id=branch,
            regulatory_approval__terminal_id=F("terminal_id"), scope="terminal")
    )


def review(request, route, pk, action=None):
    workspace = current_workspace(request.user, request.session)
    change = route == ACTION
    if not workspace or not workspace.branch_id or request.GET:
        raise PermissionDenied
    if change:
        if (request.method != "POST" or action not in CHANGES
                or request.POST.getlist("workspace_revision") != [workspace.revision]
                or any(len(request.POST.getlist(k)) != 1 for k in request.POST)
                or set(request.POST) - {"csrfmiddlewaretoken", "workspace_revision", "version", "reason"}):
            raise PermissionDenied
    elif request.method not in {"GET", "HEAD"} or action is not None:
        raise PermissionDenied

    with authorized_runtime_transaction(
        actor=request.user, business_id=workspace.business_id, branch_id=workspace.branch_id,
        page_key="settings.invoice_series", contracts=(action_for_route(LIST, "GET"),),
    ):
        if (not synchronized(DETAIL) or not can_create(request.user, workspace)
                or require_operational_workspace(request, revision=workspace.revision) != workspace):
            raise PermissionDenied
        rows = scoped_series(workspace)
        if change:
            if not synchronized(ACTION):
                raise PermissionDenied
            # Match the lifecycle service lock order before checking the reviewed version.
            get_object_or_404(BusinessEntity.objects.select_for_update(), pk=workspace.business_id,
                              primary_owner=request.user, is_active=True)
            rows = rows.select_for_update()
        series = get_object_or_404(rows.select_related("regulatory_approval"), pk=pk)
        approval = series.regulatory_approval
        version = f"{series.updated_at.isoformat()}|{approval.updated_at.isoformat()}"
        actions = TRANSITIONS.get(series.status, ()) if synchronized(ACTION) else ()
        if change:
            if action not in actions or request.POST.get("version") != version:
                raise PermissionDenied
            kwargs = dict(series_id=pk, user=request.user, request=request)
            if action != "activate":
                kwargs["reason"] = request.POST.get("reason", "").strip()
                if len(kwargs["reason"]) > 500:
                    raise PermissionDenied
            try:
                CHANGES[action](**kwargs)
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
            else:
                messages.success(request, "Invoice series updated. No invoice numbers were issued.")
            return redirect(DETAIL, pk=pk)

        terminals = POSTerminal.objects.filter(store_id=workspace.branch_id, is_active=True)
        if series.terminal_id:
            terminals = terminals.filter(pk=series.terminal_id)
        response = render(request, "sales/workspace_invoice_review.html", {
            "series": series, "approval": approval, "actions": actions, "version": version,
            "revision": workspace.revision, "terminals": terminals.order_by("code"),
            "allocation_enabled": workspace.business_id in settings.ERP_INVOICE_BUSINESS_IDS,
            "branch": Store.objects.get(pk=workspace.branch_id, business_entity_id=workspace.business_id),
        })
        add_never_cache_headers(response)
        return response
