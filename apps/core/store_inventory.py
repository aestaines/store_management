"""Reviewed branch operations beyond Stock overview."""
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from .combined_authorization import resolve_combined_actions
from .inventory_overview_pilot import enabled as overview_enabled
from .operational_workspace import require_operational_workspace
from .page_registry import page_for_route
from .route_action_registry import action_for_route
from .runtime_authorization import authorized_runtime_transaction


TOOLS = {
    "inventory:movement_list": "Review changes to stock and balances by location.",
    "inventory:adjust": "Record a correction, damaged goods or expired stock.",
    "inventory:transfer_list": "Review transfers involving this branch.",
    "inventory:count_list": "Review stock counts and their status.",
    "inventory:expiry": "Find expired batches and upcoming expiration dates.",
}
EXPORT = "inventory:expiry_export"
ROUTES = frozenset(TOOLS) | {EXPORT}


def enabled():
    return (getattr(settings, "ERP_STORE_INVENTORY_ENABLED", False)
            and settings.ERP_BUSINESS_WORKSPACE_ENABLED and overview_enabled())


def operation(route, method):
    if route not in ROUTES:
        raise PermissionDenied
    page = page_for_route(route)
    contract = action_for_route(route, method)
    if not page or not contract:
        raise PermissionDenied
    contracts = (contract,)
    if route == EXPORT:
        contracts = (action_for_route("inventory:expiry", "GET"), contract)
    return page, contracts


def synchronized(route, page):
    from .models import PageRoute
    for name in ((route, "inventory:expiry") if route == EXPORT else (route,)):
        if not PageRoute.objects.filter(
            route_name=name, slug="", page_id=page.key, page__is_active=True,
            page__module_id=page.module,
        ).exists():
            return False
    return True


def visible(actor, workspace, route):
    if not enabled() or not workspace or not workspace.branch_id:
        return False
    page, contracts = operation(route, "GET")
    return synchronized(route, page) and resolve_combined_actions(
        actor=actor, business_id=workspace.business_id, branch_id=workspace.branch_id,
        page_key=page.key, contracts=contracts,
    ).granted


def inventory_access(route, permission):
    from .decorators import access_required

    def decorate(view):
        legacy = access_required(permission)(view)

        @wraps(view)
        @login_required
        def dispatch(request, *args, **kwargs):
            if not enabled():
                return legacy(request, *args, **kwargs)
            if (not request.resolver_match or request.resolver_match.view_name != route
                    or args or kwargs):
                raise PermissionDenied
            page, contracts = operation(route, request.method)
            workspace = current_workspace(request.user, request.session)
            if not workspace or not workspace.branch_id:
                raise PermissionDenied
            if request.method == "POST":
                if request.POST.getlist("workspace_revision") != [workspace.revision]:
                    raise PermissionDenied("Workspace changed. Reopen the form.")
                if request.POST.getlist("store") != [str(workspace.branch_id)]:
                    raise PermissionDenied
                for key in ("warehouse", "variant", "quantity", "action"):
                    if len(request.POST.getlist(key)) > 1:
                        raise PermissionDenied
            with authorized_runtime_transaction(
                actor=request.user, business_id=workspace.business_id,
                branch_id=workspace.branch_id, page_key=page.key, contracts=contracts,
            ):
                if not synchronized(route, page) or require_operational_workspace(
                    request, revision=workspace.revision,
                ) != workspace:
                    raise PermissionDenied
                request.inventory_overview_workspace = workspace
                response = view(request)
                add_never_cache_headers(response)
                return response

        return dispatch
    return decorate
