"""Business-wide customer directory entered through an authorized branch."""
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from .action_registry import CUSTOMER_ACTIONS
from .authorization_scope import valid_scope_id
from .combined_authorization import resolve_combined_actions
from .models import PageRoute
from .operational_workspace import require_operational_workspace
from .page_registry import BY_KEY
from .route_action_registry import CUSTOMER_ROUTES, action_for_route
from .runtime_authorization import authorized_runtime_transaction

PAGE = BY_KEY["business.customers"]
PAGES = {PAGE.key}
ROUTES = frozenset(row[0] for row in CUSTOMER_ROUTES)
TOOLS = {"customers:customer_list": "Find customer contacts and manage standing discounts."}
VIEW, CREATE, UPDATE, DISCOUNT, ELIGIBILITY, STATUS = CUSTOMER_ACTIONS
EXTRA = {
    DISCOUNT: {"discount_percent"},
    ELIGIBILITY: {"statutory_discount_type", "statutory_id_last4", "statutory_id_verified",
                  "bnpc_id_verified", "bnpc_booklet_verified"},
}


def enabled():
    return settings.ERP_STORE_CUSTOMERS_ENABLED and settings.ERP_BUSINESS_WORKSPACE_ENABLED


def synchronized():
    rows = PageRoute.objects.filter(page_id=PAGE.key, page__module_id=PAGE.module,
                                    page__is_active=True).values_list("route_name", "slug")
    return set(rows) == {(r, "") for r in ROUTES}


def visible(actor, scope, action=VIEW):
    if not enabled() or not scope or not scope.branch_id or not synchronized():
        return False
    contracts = (VIEW,) if action == VIEW else (VIEW, action)
    if action in EXTRA:
        contracts = (VIEW, UPDATE, action)
    return resolve_combined_actions(
        actor=actor, business_id=scope.business_id, branch_id=scope.branch_id,
        page_key=PAGE.key, contracts=contracts,
    ).granted


def guard(route, legacy):
    @wraps(legacy)
    @login_required
    def dispatch(request, *args, **kwargs):
        if not enabled():
            return legacy(request, *args, **kwargs)
        scope = current_workspace(request.user, request.session)
        action = action_for_route(route, request.method)
        needs_pk = route not in {"customers:customer_list", "customers:customer_create"}
        if (not scope or not scope.branch_id or not request.resolver_match
                or request.resolver_match.view_name != route or route not in ROUTES or not action
                or args or set(kwargs) != ({"pk"} if needs_pk else set())
                or (needs_pk and not valid_scope_id(kwargs["pk"]))
                or set(request.GET) & {"business", "business_id", "business_entity", "business_entity_id",
                                       "branch", "branch_id", "store", "store_id"}):
            raise PermissionDenied
        contracts = [VIEW] if action == VIEW else [VIEW, action]
        if request.method == "POST":
            if (request.POST.getlist("workspace_revision") != [scope.revision]
                    or any(len(request.POST.getlist(k)) != 1 for k in request.POST)):
                raise PermissionDenied
            if action == UPDATE:
                contracts.extend(c for c, fields in EXTRA.items() if fields.intersection(request.POST))
        with authorized_runtime_transaction(actor=request.user, business_id=scope.business_id,
                                            branch_id=scope.branch_id, page_key=PAGE.key, contracts=contracts):
            if not synchronized() or require_operational_workspace(request, revision=scope.revision) != scope:
                raise PermissionDenied
            from apps.customers.workspace import directory
            response = directory(request, scope, route, kwargs.get("pk"))
            add_never_cache_headers(response)
            return response
    return dispatch
