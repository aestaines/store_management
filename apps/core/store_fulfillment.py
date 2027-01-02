"""Branch-scoped preparation and delivery grants, independent of payment review."""
from contextlib import contextmanager
from django.core.exceptions import PermissionDenied
from apps.stores.business_workspace_session import current_workspace
from . import store_commerce
from .action_registry import PREPARATION_ACTIONS, DELIVERY_ACTIONS
from .combined_authorization import resolve_combined_actions
from .models import PageRoute, ResourceCapability
from .operational_workspace import require_operational_workspace
from .page_registry import BY_KEY
from .route_action_registry import action_for_route
from .runtime_authorization import authorized_runtime_transaction
from .entitlements import module_status

PAGES = {"preparation": ("commerce.preparation", PREPARATION_ACTIONS),
         "delivery": ("commerce.delivery", DELIVERY_ACTIONS)}

def contracts(area, action):
    by_action = {c.action: c for c in PAGES[area][1]}
    return (by_action["view"],) if action == "view" else (by_action["view"], by_action[action])

def synchronized(area):
    key, actions = PAGES[area]
    page = BY_KEY[key]
    routes = PageRoute.objects.filter(page_id=key, page__module_id=page.module, page__is_active=True)
    caps = ResourceCapability.objects.filter(resource__module_id=page.module, resource__code=actions[0].resource,
        is_active=True, resource__is_active=True, action__is_active=True)
    return (set(routes.values_list("route_name", "slug")) == {(r, "") for r in page.routes}
            and set(caps.values_list("action__code", flat=True)) >= {c.action for c in actions})

def visible(actor, scope, area, action="view"):
    return bool(store_commerce.enabled() and scope and scope.branch_id and synchronized(area)
        and resolve_combined_actions(actor=actor, business_id=scope.business_id,
            branch_id=scope.branch_id, page_key=PAGES[area][0], contracts=contracts(area, action)).granted)

def delivery_enabled(order):
    return module_status(business_id=order.business_id, branch_id=order.branch_id,
                         key=DELIVERY_ACTIONS[0].module).entitled

@contextmanager
def access(request, area, action, *, allow_files=False):
    scope = current_workspace(request.user, request.session)
    page = BY_KEY[PAGES[area][0]]
    required = contracts(area, action)
    route = request.resolver_match.view_name
    if (not store_commerce.enabled() or not scope or not scope.branch_id or route not in page.routes
            or action_for_route(route, request.method) != required[-1]):
        raise PermissionDenied
    if request.method == "POST" and (request.GET or (request.FILES and not allow_files)
            or request.POST.getlist("workspace_revision") != [scope.revision]
            or any(len(values) != 1 for _, values in request.POST.lists())):
        raise PermissionDenied("Reopen the current workspace.")
    with authorized_runtime_transaction(actor=request.user, business_id=scope.business_id,
            branch_id=scope.branch_id, page_key=page.key, contracts=required) as business:
        if not synchronized(area) or require_operational_workspace(request, revision=scope.revision) != scope:
            raise PermissionDenied
        yield scope, business
