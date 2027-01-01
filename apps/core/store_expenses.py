"""Expense routes require a validated branch, page access and every requested action."""
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from apps.stores.workspace import current
from .action_registry import EXPENSE_ACTIONS, EXPENSES, TREASURY, action_for
from .authorization_scope import valid_scope_id
from .combined_authorization import resolve_combined_actions
from .models import PageRoute
from .operational_workspace import require_operational_workspace
from .page_registry import BY_KEY, page_for_route
from .route_action_registry import EXPENSE_ROUTES, action_for_route
from .runtime_authorization import authorized_runtime_transaction

ROUTES = frozenset(row[0] for row in EXPENSE_ROUTES)
PAGES = frozenset(page_for_route(route).key for route in ROUTES)
TOOLS = {
    "expenses:request_list": "Submit expenses and track approval and payment status.",
    "expenses:expense_list": "Review spending and receipts for this branch.",
    "expenses:category_list": "Organize expense categories across this business.",
}


REQUEST_ROUTES = {"expenses:request_list", "expenses:request_submit"}


def enabled():
    return settings.ERP_BUSINESS_WORKSPACE_ENABLED and settings.ERP_STORE_EXPENSES_ENABLED


def synchronized(page):
    rows = PageRoute.objects.filter(page_id=page.key, page__module_id=EXPENSES,
                                    page__is_active=True).values_list("route_name", "slug")
    return set(rows) == {(route, "") for route in page.routes}


def required(action):
    view = action_for(EXPENSES, action.resource, "view")
    return (view,) if view == action else (view, action)


def requests_available(scope):
    from . import store_treasury
    return bool(enabled() and scope and store_treasury.controls_expense_scope(scope.business_id, scope.branch_id))


def branch_requests_visible(actor, scope):
    """The existing records view plus a distinct same-branch monitoring action."""
    page = BY_KEY["business.expenses"]
    return bool(requests_available(scope) and synchronized(page) and resolve_combined_actions(
        actor=actor, business_id=scope.business_id, branch_id=scope.branch_id,
        page_key=page.key, contracts=required(action_for(EXPENSES, "records", "view_requests_branch")),
    ).granted)


def visible(actor, scope, route):
    if not enabled() or not scope or not scope.branch_id or route not in ROUTES:
        return False
    if route in REQUEST_ROUTES and not requests_available(scope):
        return False
    page = page_for_route(route)
    action = action_for_route(route, "POST" if route in {"expenses:expense_delete", "expenses:request_submit"} else "GET")
    return synchronized(page) and resolve_combined_actions(
        actor=actor, business_id=scope.business_id, branch_id=scope.branch_id,
        page_key=page.key, contracts=required(action),
    ).granted


def records_visible(actor, scope):
    return visible(actor, scope, "expenses:expense_list")


def access(view):
    from apps.core.decorators import access_required
    from apps.expenses.scope import expense_workspace
    legacy = access_required("accounts.manage_expenses")(expense_workspace(view))
    route = "expenses:" + view.__name__

    @wraps(view)
    @login_required
    def dispatch(request, *args, **kwargs):
        if not enabled():
            return legacy(request, *args, **kwargs)
        scope = current_workspace(request.user, request.session)
        action = action_for_route(route, request.method)
        needs_pk = route.endswith(("_edit", "_delete", "_receipt"))
        forbidden = {"business", "business_id", "business_entity", "business_entity_id", "branch", "branch_id", "store_id"}
        if (not scope or not scope.branch_id or not action or route not in ROUTES
                or not request.resolver_match or request.resolver_match.view_name != route
                or args or set(kwargs) != ({"pk"} if needs_pk else set())
                or (needs_pk and not valid_scope_id(kwargs["pk"]))
                or set(request.GET) & (forbidden | {"store"})):
            raise PermissionDenied
        if request.method == "POST":
            if (request.POST.getlist("workspace_revision") != [scope.revision]
                    or set(request.POST) & forbidden or any(len(request.POST.getlist(k)) != 1 for k in request.POST)
                    or ("store" in request.POST and request.POST["store"] != str(scope.branch_id))):
                raise PermissionDenied
        if route in REQUEST_ROUTES and not requests_available(scope):
            raise PermissionDenied("Controlled expense requests are unavailable.")
        page = page_for_route(route)
        with authorized_runtime_transaction(
            actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id,
            page_key=page.key, contracts=required(action),
            additional_modules=(TREASURY,) if route in REQUEST_ROUTES else (),
        ):
            if route in REQUEST_ROUTES and not requests_available(scope):
                raise PermissionDenied("Controlled expense requests are unavailable.")
            if not synchronized(page) or require_operational_workspace(request, revision=scope.revision) != scope:
                raise PermissionDenied
            request.expense_branch = current(request)
            if not request.expense_branch or request.expense_branch.pk != scope.branch_id:
                raise PermissionDenied
            request.expense_revision = scope.revision
            request.expense_scope = scope
            response = view(request, **kwargs)
            add_never_cache_headers(response)
            return response
    return dispatch
