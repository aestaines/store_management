"""Reviewed seller scope, separate from the authenticated buyer boundary."""
from contextlib import contextmanager

from django.conf import settings
from django.core.exceptions import PermissionDenied

from apps.stores.business_workspace_session import current_workspace
from .action_registry import COMMERCE, COMMERCE_ACTIONS
from .combined_authorization import resolve_combined_actions
from .models import PageRoute, ResourceCapability
from .operational_workspace import require_operational_workspace
from .page_registry import BY_KEY
from .route_action_registry import COMMERCE_ROUTES, action_for_route
from .runtime_authorization import authorized_runtime_transaction

PAGE = BY_KEY["commerce.requests"]
VIEW, REVIEW, CONFIGURE = COMMERCE_ACTIONS
ROUTES = frozenset(row[0] for row in COMMERCE_ROUTES)
TOOLS = {"commerce:queue": "Review online orders and requests for quotation."}


def enabled():
    from apps.customers import discovery_policy
    return bool(settings.ERP_COMMERCE_ENABLED and settings.ERP_BUSINESS_WORKSPACE_ENABLED
                and discovery_policy.enabled())


def synchronized():
    routes = PageRoute.objects.filter(page_id=PAGE.key, page__module_id=COMMERCE, page__is_active=True)
    actions = ResourceCapability.objects.filter(resource__module_id=COMMERCE, resource__code="requests",
        is_active=True, resource__is_active=True, action__is_active=True)
    return (set(routes.values_list("route_name", "slug")) == {(route, "") for route in ROUTES}
            and set(actions.values_list("action__code", flat=True)) >= {c.action for c in COMMERCE_ACTIONS})


def contracts(action):
    return (VIEW,) if action == VIEW else (VIEW, action)


def visible(actor, scope, action=VIEW):
    return bool(enabled() and scope and scope.branch_id and synchronized() and resolve_combined_actions(
        actor=actor, business_id=scope.business_id, branch_id=scope.branch_id,
        page_key=PAGE.key, contracts=contracts(action)).granted)


@contextmanager
def seller_access(request, action):
    scope = current_workspace(request.user, request.session)
    route = request.resolver_match.view_name
    if (not enabled() or not scope or not scope.branch_id or route not in ROUTES
            or action_for_route(route, request.method) != action):
        raise PermissionDenied
    if request.method == "POST" and (request.GET or request.FILES
            or request.POST.getlist("workspace_revision") != [scope.revision]
            or any(len(values) != 1 for _, values in request.POST.lists())):
        raise PermissionDenied("Reopen the current business workspace.")
    with authorized_runtime_transaction(actor=request.user, business_id=scope.business_id,
            branch_id=scope.branch_id, page_key=PAGE.key, contracts=contracts(action)) as business:
        if not synchronized() or require_operational_workspace(request, revision=scope.revision) != scope:
            raise PermissionDenied
        yield scope, business
