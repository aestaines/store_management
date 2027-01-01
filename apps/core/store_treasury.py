"""Fail-closed operational authorization for the shared treasury module."""
from contextlib import contextmanager
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from .action_registry import TREASURY, TREASURY_ACTIONS, action_for
from .combined_authorization import resolve_combined_actions
from .models import PageRoute
from .operational_workspace import require_operational_workspace
from .page_registry import BY_KEY
from .route_action_registry import TREASURY_ROUTES, action_for_route
from .runtime_authorization import authorized_runtime_transaction

ROUTES = frozenset(row[0] for row in TREASURY_ROUTES)
TOOLS = {"treasury:index": "Manage verified funds and transfers.",
         "treasury:expense_list": "Review and disburse approved expenses."}
PAGES = {"treasury.funds", "treasury.expenses"}


def enabled():
    return settings.ERP_BUSINESS_WORKSPACE_ENABLED and settings.ERP_TREASURY_ENABLED


def controls_expense_scope(business_id, branch_id):
    """Once entitled and enabled, new expenses must use controlled payment."""
    from .entitlements import module_status
    return bool(enabled() and business_id and branch_id and module_status(
        business_id=business_id, branch_id=branch_id, key=TREASURY).ready)


def controls_expenses(branch):
    return bool(branch and controls_expense_scope(branch.business_entity_id, branch.pk))


def synchronized(page_key):
    page = BY_KEY[page_key]
    return set(PageRoute.objects.filter(page_id=page.key, page__module_id=TREASURY, page__is_active=True)
               .values_list("route_name", "slug")) == {(route, "") for route in page.routes}


def contracts(resource, action):
    codes = ("view",) if action == "view" else ("view", action)
    return tuple(action_for(TREASURY, resource, code) for code in codes)


def allowed(actor, scope, resource, action="view"):
    page = "treasury." + resource
    return bool(enabled() and scope and scope.branch_id and synchronized(page) and resolve_combined_actions(
        actor=actor, business_id=scope.business_id, branch_id=scope.branch_id, page_key=page,
        contracts=contracts(resource, action)).granted)


def visible(actor, scope, route):
    return route in TOOLS and allowed(actor, scope, "funds" if route == "treasury:index" else "expenses")


@contextmanager
def authorization(actor, scope, resource, action):
    page = "treasury." + resource
    if not enabled() or not scope or not scope.branch_id or not synchronized(page):
        raise PermissionDenied
    with authorized_runtime_transaction(actor=actor, business_id=scope.business_id,
                                        branch_id=scope.branch_id, page_key=page,
                                        contracts=contracts(resource, action)):
        if not synchronized(page):
            raise PermissionDenied
        yield


def access(view):
    @wraps(view)
    @login_required
    def dispatch(request, *args, **kwargs):
        scope = current_workspace(request.user, request.session)
        route = "treasury:" + view.__name__
        contract = action_for_route(route, request.method)
        if (not request.resolver_match or request.resolver_match.view_name != route or route not in ROUTES
                or not contract or args or kwargs or not scope or not scope.branch_id):
            raise PermissionDenied
        if request.method == "POST" and (request.POST.getlist("workspace_revision") != [scope.revision]
                or any(len(v) != 1 for _, v in request.POST.lists()) or request.GET
                or any(len(v) != 1 for _, v in request.FILES.lists())):
            raise PermissionDenied
        with authorization(request.user, scope, contract.resource, contract.action):
            if require_operational_workspace(request, revision=scope.revision) != scope:
                raise PermissionDenied
            response = view(request, scope)
            add_never_cache_headers(response)
            return response
    return dispatch
