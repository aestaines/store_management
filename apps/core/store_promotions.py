"""Promotion routes require a validated branch, page access and every requested action."""
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import BusinessEntity
from .action_registry import PROMOTION_ACTIONS, PROMOTIONS, action_for
from .authorization_scope import valid_scope_id
from .combined_authorization import resolve_combined_actions
from .models import PageRoute
from .operational_workspace import require_operational_workspace
from .page_registry import page_for_route
from .route_action_registry import PROMOTION_ROUTES, action_for_route
from .runtime_authorization import authorized_runtime_transaction

ROUTES = frozenset(row[0] for row in PROMOTION_ROUTES)
PAGES = frozenset(page_for_route(route).key for route in ROUTES)
TOOLS = {
    "promotions:list": "Review discount dates and product coverage.",
    "promotions:report": "Review discounts and sales for the selected branch.",
}


def enabled():
    return settings.ERP_BUSINESS_WORKSPACE_ENABLED and settings.ERP_STORE_PROMOTIONS_ENABLED


def synchronized(page):
    rows = PageRoute.objects.filter(page_id=page.key, page__module_id=PROMOTIONS,
                                    page__is_active=True).values_list("route_name", "slug")
    return set(rows) == {(route, "") for route in page.routes}


def required(action):
    view = action_for(PROMOTIONS, action.resource, "view")
    return (view,) if view == action else (view, action)


def visible(actor, scope, route):
    if not enabled() or not scope or not scope.branch_id or route not in ROUTES:
        return False
    page = page_for_route(route)
    action = action_for_route(route, "POST" if route in {"promotions:delete", "promotions:toggle_status"} else "GET")
    return synchronized(page) and resolve_combined_actions(
        actor=actor, business_id=scope.business_id, branch_id=scope.branch_id,
        page_key=page.key, contracts=required(action),
    ).granted


def offers_visible(actor, scope):
    return visible(actor, scope, "promotions:list")


def access(permission):
    from apps.core.decorators import access_required

    def decorate(view):
        legacy = access_required(permission)(view)
        route = "promotions:" + view.__name__.removeprefix("promotion_")

        @wraps(view)
        @login_required
        def dispatch(request, *args, **kwargs):
            if not enabled():
                return legacy(request, *args, **kwargs)
            scope = current_workspace(request.user, request.session)
            action = action_for_route(route, request.method)
            detail = route in {"promotions:detail", "promotions:edit", "promotions:delete", "promotions:toggle_status"}
            forbidden = {"business", "business_id", "business_entity", "business_entity_id", "branch", "branch_id", "store_id"}
            if (not scope or not scope.branch_id or not action or route not in ROUTES
                    or not request.resolver_match or request.resolver_match.view_name != route
                    or args or set(kwargs) != ({"pk"} if detail else set())
                    or (detail and not valid_scope_id(kwargs["pk"]))
                    or set(request.GET) & forbidden or ("store" in request.GET and action.resource != "performance")
                    or any(len(request.GET.getlist(k)) != 1 for k in request.GET)):
                raise PermissionDenied
            if request.method == "POST":
                if (request.POST.getlist("workspace_revision") != [scope.revision]
                        or set(request.POST) & (forbidden | {"store", "is_active"})
                        or any(len(request.POST.getlist(k)) != 1 for k in request.POST if k not in {"stores", "products"})):
                    raise PermissionDenied
            page = page_for_route(route)
            with authorized_runtime_transaction(
                actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id,
                page_key=page.key, contracts=required(action),
            ):
                if not synchronized(page) or require_operational_workspace(request, revision=scope.revision) != scope:
                    raise PermissionDenied
                if request.method == "POST":
                    # Serialize overlapping coverage checks across all branches of this business.
                    BusinessEntity.objects.select_for_update().get(pk=scope.business_id)
                request.promotion_scope = scope
                response = view(request, **kwargs)
                add_never_cache_headers(response)
                return response
        return dispatch
    return decorate
