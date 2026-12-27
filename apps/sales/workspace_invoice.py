"""Draft creation requires both workspace ownership and the invoice manager permission."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils.cache import add_never_cache_headers

from apps.core.operational_workspace import require_operational_workspace
from apps.core.route_action_registry import action_for_route
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.core.store_sales import synchronized
from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import BusinessEntity, POSTerminal, RegulatoryApproval, Store
from .invoice_series_forms import InvoiceSeriesForm
from .invoice_series_services import create_invoice_series

LIST = "sales:invoice_series_list"
CREATE = "sales:invoice_series_create"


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
