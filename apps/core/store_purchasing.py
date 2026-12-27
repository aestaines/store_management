"""Opt-in purchasing permissions, shared by navigation and request dispatch."""
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import Store
from .action_registry import PURCHASING_ACTIONS, action_for
from .authorization_scope import valid_scope_id
from .combined_authorization import resolve_combined_actions
from .models import PageRoute
from .operational_workspace import require_operational_workspace
from .page_registry import page_for_route
from .route_action_registry import PURCHASING_ROUTES, action_for_route
from .runtime_authorization import authorized_runtime_transaction

TOOLS = {
    "suppliers:supplier_list": "Manage supplier records shared by this business.",
    "purchases:order_list": "Prepare and review orders for this branch.",
    "purchases:payment_create": "Check order balances and payments at this branch.",
    "purchases:return_list": "Review supplier returns and stock credits.",
    "purchases:receipt_list": "Check deliveries posted to branch stock.",
}
ROUTES = frozenset(row[0] for row in PURCHASING_ROUTES)
PAGES = frozenset(page_for_route(route).key for route in ROUTES)
NO_PK = {*TOOLS, "purchases:return_create", "suppliers:supplier_create", "purchases:order_create"}


def enabled():
    return settings.ERP_STORE_PURCHASING_ENABLED and settings.ERP_BUSINESS_WORKSPACE_ENABLED


def operation(route, method):
    contract = action_for_route(route, method)
    if route not in ROUTES or not contract:
        raise PermissionDenied
    page = page_for_route(route)
    base = action_for(contract.module, contract.resource, "view")
    if contract.resource == "directory" and contract.action in ("link", "unlink"):
        return page, (base, action_for(contract.module, "directory", "catalogue"), contract)
    return page, (base, contract) if base and base != contract else (contract,)


def synchronized(page):
    routes = PageRoute.objects.filter(page_id=page.key, page__module_id=page.module,
                                      page__is_active=True).values_list("route_name", "slug")
    return set(routes) == {(name, "") for name in page.routes}


def visible(actor, scope, route, method="GET"):
    if not enabled() or not scope or not scope.branch_id or route not in ROUTES:
        return False
    page, contracts = operation(route, method)
    return synchronized(page) and resolve_combined_actions(
        actor=actor, business_id=scope.business_id, branch_id=scope.branch_id,
        page_key=page.key, contracts=contracts,
    ).granted


def guard(route, legacy):
    @wraps(legacy)
    @login_required
    def dispatch(request, *args, **kwargs):
        if not enabled():
            return legacy(request, *args, **kwargs)
        page, contracts = operation(route, request.method)
        scope = current_workspace(request.user, request.session)
        if (not scope or not scope.branch_id or not request.resolver_match
                or request.resolver_match.view_name != route or args
                or set(kwargs) != (set() if route in NO_PK else {"pk"})
                or ("pk" in kwargs and not valid_scope_id(kwargs["pk"]))
                or any(len(request.GET.getlist(key)) != 1 for key in request.GET)
                or set(request.GET) & {"business", "business_id", "store", "store_id", "branch",
                                       "branch_id", "warehouse", "warehouse_id"}):
            raise PermissionDenied
        if request.method == "POST" and (
                request.POST.getlist("workspace_revision") != [scope.revision]
                or any(len(request.POST.getlist(k)) != 1 for k in request.POST)):
            raise PermissionDenied
        with authorized_runtime_transaction(actor=request.user, business_id=scope.business_id,
                                            branch_id=scope.branch_id, page_key=page.key, contracts=contracts):
            if (not synchronized(page)
                    or require_operational_workspace(request, revision=scope.revision) != scope):
                raise PermissionDenied
            if route in {"purchases:order_approve", "purchases:order_receive", "purchases:return_create"} and not visible(
                    request.user, scope, "purchases:order_detail"):
                raise PermissionDenied
            from apps.purchases.workspace import purchasing_page
            branch = Store.objects.get(pk=scope.branch_id, business_entity_id=scope.business_id, is_active=True)
            response = purchasing_page(request, scope, branch, route, kwargs.get("pk"))
            add_never_cache_headers(response)
            return response
    return dispatch
