"""Feature-gated, coordinated authorization for financial obligations."""
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from . import store_treasury
from .action_registry import OBLIGATIONS, OBLIGATION_ACTIONS, action_for
from .combined_authorization import resolve_combined_actions
from .models import PageRoute
from .operational_workspace import require_operational_workspace
from .page_registry import BY_KEY
from .route_action_registry import OBLIGATION_ROUTES, action_for_route
from .runtime_authorization import authorized_runtime_transaction

ROUTES = frozenset(row[0] for row in OBLIGATION_ROUTES)
TOOLS = {"obligations:payables": "Monitor supplier obligations and payments.",
         "obligations:receivables": "Monitor customer balances and collections."}
PAGES = {"obligations.payables", "obligations.receivables"}


def enabled():
    return store_treasury.enabled() and settings.ERP_OBLIGATIONS_ENABLED


def synchronized(page):
    return set(PageRoute.objects.filter(page_id=page, page__module_id=OBLIGATIONS, page__is_active=True)
               .values_list("route_name", "slug")) == {(r, "") for r in BY_KEY[page].routes}


def contracts(resource, action):
    return tuple(action_for(OBLIGATIONS, resource, a) for a in (("view",) if action == "view" else ("view", action)))


def allowed(actor, scope, resource, action="view"):
    page = "obligations." + resource
    return bool(enabled() and scope and scope.branch_id and synchronized(page) and resolve_combined_actions(
        actor=actor, business_id=scope.business_id, branch_id=scope.branch_id,
        page_key=page, contracts=contracts(resource, action)).granted)


def visible(actor, scope, route):
    return route in TOOLS and allowed(actor, scope, route.split(":")[1])


def access(view):
    @wraps(view)
    @login_required
    def dispatch(request, *args, **kwargs):
        scope = current_workspace(request.user, request.session)
        route = "obligations:" + view.__name__
        contract = action_for_route(route, request.method)
        if (not enabled() or not scope or not scope.branch_id or not request.resolver_match
                or request.resolver_match.view_name != route or not contract or contract.module != OBLIGATIONS
                or args or kwargs):
            raise PermissionDenied
        if request.method == "POST" and (request.GET or request.FILES
                or request.POST.getlist("workspace_revision") != [scope.revision]
                or any(len(v) != 1 for _, v in request.POST.lists())):
            raise PermissionDenied
        page = "obligations." + contract.resource
        with authorized_runtime_transaction(actor=request.user, business_id=scope.business_id,
                branch_id=scope.branch_id, page_key=page, contracts=contracts(contract.resource, contract.action)):
            if not synchronized(page) or require_operational_workspace(request, revision=scope.revision) != scope:
                raise PermissionDenied
            response = view(request, scope)
            add_never_cache_headers(response)
            return response
    return dispatch
