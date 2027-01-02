"""Storefront branding is separate from product publication and credit decisions."""
from contextlib import contextmanager

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_GET

from apps.audit_logs import services as audit
from apps.core import store_commerce, store_customers
from apps.core.action_registry import CATALOG
from apps.core.operational_workspace import require_operational_workspace
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.stores.business_workspace_session import current_workspace
from . import discovery_policy, discovery_views, portal_policy, portal_uploads
from .models import CustomerStorefront

ROUTES = {"customer_portal:branding", "customer_portal:branding_preview"}


def allowed(actor, scope):
    return bool(scope and scope.branch_id and not portal_policy.portal_only(actor) and
                discovery_policy.enabled() and (
                    store_customers.visible(actor, scope, store_customers.UPDATE) or
                    store_commerce.visible(actor, scope, store_commerce.CONFIGURE)))


@contextmanager
def access(request):
    scope = current_workspace(request.user, request.session)
    if not allowed(request.user, scope):
        raise PermissionDenied
    if store_customers.visible(request.user, scope, store_customers.UPDATE):
        page, contracts = store_customers.PAGE.key, (store_customers.VIEW, store_customers.UPDATE)
    else:
        page, contracts = store_commerce.PAGE.key, store_commerce.contracts(store_commerce.CONFIGURE)
    with authorized_runtime_transaction(actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id,
            page_key=page, contracts=contracts, additional_modules=(CATALOG, store_customers.PAGE.module)) as business:
        if not allowed(request.user, scope) or require_operational_workspace(request, revision=scope.revision) != scope:
            raise PermissionDenied
        row = get_object_or_404(CustomerStorefront.objects.select_for_update(), business=business, branch_id=scope.branch_id)
        yield scope, row


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def manage(request):
    new_key = None
    try:
        with access(request) as (scope, row):
            token = discovery_views.version(scope, row)
            if request.method == "POST":
                if (request.GET or set(request.POST) - {"workspace_revision", "version", "operation", "csrfmiddlewaretoken"}
                        or any(len(v) != 1 for _, v in request.POST.lists())
                        or request.POST.get("workspace_revision") != scope.revision or request.POST.get("version") != token
                        or set(request.FILES) - {"image"} or len(request.FILES.getlist("image")) > 1):
                    raise PermissionDenied
                operation = request.POST.get("operation")
                if operation == "upload":
                    data, extension = portal_uploads.validated(request.FILES.get("image"), branding=True)
                    new_key = portal_uploads.save("branding", data, extension)
                elif operation != "remove" or request.FILES:
                    raise PermissionDenied
                old = row.branding_key
                row.branding_key = new_key or ""
                row.save(update_fields=["branding_key", "updated_at"])
                if old:
                    transaction.on_commit(lambda: portal_uploads.storage().delete(old), robust=True)
                audit.record(audit.Action.CONFIG, "customers", request=request, instance=row,
                             new={"branding": bool(row.branding_key)}, message="Storefront branding updated")
                messages.success(request, "Business image updated.")
                return redirect("customer_portal:branding")
            return render(request, "customer_portal/branding.html", {"storefront": row, "revision": scope.revision, "version": token})
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect("customer_portal:branding")
    except Exception:
        if new_key:
            portal_uploads.storage().delete(new_key)
        raise


@login_required
@never_cache
@require_GET
def preview(request):
    with access(request) as (_, row):
        return portal_uploads.serve(row.branding_key, "branding")


@login_required
@never_cache
@require_GET
def image(request, pk):
    discovery_views.buyer(request)
    row = discovery_views.seller(request, pk)
    return portal_uploads.serve(row.branding_key, "branding")
