"""Reviewed seller scope, separate from the authenticated buyer boundary."""
from contextlib import contextmanager

from django.conf import settings
from django.core.exceptions import PermissionDenied

from apps.stores.business_workspace_session import current_workspace
from .action_registry import COMMERCE, COMMERCE_ACTIONS
from .combined_authorization import resolve_combined_actions
from .models import PageRoute, ResourceCapability
from .entitlements import module_status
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


def owner_setup_issue(business, branch, *, snapshot=None):
    """Explain unavailable seller navigation to the primary owner; never grant access."""
    from apps.catalog import secure_products
    from apps.customers import portal_policy

    if not settings.ERP_COMMERCE_ENABLED:
        return "Enable ERP_COMMERCE_ENABLED in the development settings and restart the server."
    if not settings.ERP_BUSINESS_WORKSPACE_ENABLED:
        return "Enable the business workspace in the development settings."
    if not settings.ERP_CUSTOMER_PORTAL_ENABLED or not settings.ERP_CUSTOMER_DISCOVERY_ENABLED:
        return "Enable the customer portal and business discovery in the development settings."
    if not portal_policy.enabled():
        return "The customer portal pilot requires DEBUG, a development/test environment and MySQL/MariaDB."
    if not secure_products.enabled():
        return "Enable the reviewed catalog products pilot."
    if not secure_products._synchronized(secure_products.LIST):
        return "Activate the reviewed catalog Products page before enabling online orders."
    if not enabled():
        return "Complete the customer discovery prerequisites."
    status = module_status(business_id=business.pk, key=COMMERCE,
                           branch_id=branch.pk if branch else None, snapshot=snapshot)
    if not status.entitled:
        return {
            "unavailable": "Synchronize and enable E-commerce and all required modules in the platform registry.",
            "outside_plan": "The current plan must include E-commerce, Catalog, Customers, Inventory and Sales.",
            "suspended": "E-commerce or a required module is suspended in the business subscription.",
            "inactive": "The subscription or its plan is inactive.",
            "outside_term": "The subscription is outside its effective dates.",
            "no_subscription": "No active business subscription was found.",
        }.get(status.reason, "Review the subscription and required module availability.")
    if not synchronized():
        return "Synchronize the page and capability registries, then run prepare_commerce --apply."
    if "branch" in status.missing:
        return "Choose an active branch to open E-commerce."
    if "warehouse" in status.missing or "default_warehouse" in status.missing:
        return "Configure an active default warehouse for the selected branch in Settings."
    if not status.ready:
        return "Complete the selected branch setup."
    if not business.primary_owner_id:
        return "Assign an active primary business owner."
    decision = resolve_combined_actions(
        actor=business.primary_owner, business_id=business.pk, branch_id=branch.pk,
        page_key=PAGE.key, contracts=(VIEW,))
    if not decision.granted:
        return "The primary owner did not pass the reviewed page and action authorization checks."
    return ""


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
