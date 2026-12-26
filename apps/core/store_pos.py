"""Opt-in primary-branch POS. No grants inferred from a legacy cashier role."""
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from apps.stores.selectors import get_active_store
from .action_registry import POS, POS_ACTIONS
from .combined_authorization import resolve_combined_actions
from .models import PageRoute
from .operational_workspace import require_operational_workspace
from .page_registry import BY_KEY
from .runtime_authorization import authorized_runtime_transaction

PAGE = "pos.checkout"
OPEN, CHECKOUT = POS_ACTIONS
ROUTES = frozenset(BY_KEY[PAGE].routes) | {"sales:receipt"}
READ = {"sales:pos", "sales:api_terminal_options", "sales:api_lookup", "sales:api_search", "sales:receipt"}
PAY = {"sales:api_payment_proof_upload", "sales:api_checkout"}
WRITE = PAY | {"sales:api_preview", "sales:api_terminal_acquire",
               "sales:api_terminal_heartbeat", "sales:api_terminal_release"}


def enabled():
    return settings.ERP_STORE_POS_ENABLED


def ready():
    return enabled() and settings.ERP_BUSINESS_WORKSPACE_ENABLED and settings.ERP_STORE_SALES_READ_ENABLED


def synchronized():
    names = PageRoute.objects.filter(page_id=PAGE, page__module_id=POS, page__is_active=True,
                                     slug="").values_list("route_name", flat=True)
    return set(names) == set(BY_KEY[PAGE].routes)


def permitted(actor, workspace, contracts):
    return resolve_combined_actions(actor=actor, business_id=workspace.business_id,
                                    branch_id=workspace.branch_id, page_key=PAGE,
                                    contracts=contracts).granted


def visible(actor, workspace):
    return bool(ready() and workspace and workspace.branch_id and actor.store_id == workspace.branch_id
                and synchronized() and permitted(actor, workspace, (OPEN,)))


def guard(route, legacy):
    """Run the original checkout/lease services only after a fresh scoped decision."""
    @wraps(legacy)
    @login_required
    def dispatch(request, *args, **kwargs):
        if not enabled():
            return legacy(request, *args, **kwargs)
        if (not ready() or not request.resolver_match or request.resolver_match.view_name != route
                or not ((route in READ and request.method == "GET")
                        or (route in WRITE and request.method == "POST"))):
            raise PermissionDenied
        if set(request.GET) & {"business", "business_id", "branch", "branch_id", "store", "store_id",
                              "warehouse", "warehouse_id", "hold"}:
            raise PermissionDenied
        scope = current_workspace(request.user, request.session)
        if not scope or not scope.branch_id or request.user.store_id != scope.branch_id:
            raise PermissionDenied
        if route in WRITE and request.headers.get("X-POS-Workspace") != scope.revision:
            raise PermissionDenied("Reopen the POS terminal in the current workspace.")
        if route in PAY and (
                not request.session.get("pos_terminal_token")
                or request.headers.get("X-POS-Terminal") != str(request.session.get("pos_terminal_id"))
                or request.headers.get("X-POS-Lease") != request.session.get("pos_terminal_token")):
            raise PermissionDenied("Acquire the terminal before charging a sale.")
        contracts = POS_ACTIONS if route in PAY or route == "sales:receipt" else (OPEN,)
        with authorized_runtime_transaction(actor=request.user, business_id=scope.business_id,
                                            branch_id=scope.branch_id, page_key=PAGE, contracts=contracts):
            store = get_active_store(request.user)
            if (not store or store.pk != scope.branch_id or store.business_entity_id != scope.business_id
                    or not synchronized() or require_operational_workspace(request, revision=scope.revision) != scope
                    or store.warehouses.filter(is_active=True, is_default=True).count() != 1):
                raise PermissionDenied
            request.pos_revision = scope.revision
            request.pos_checkout = route == "sales:pos" and permitted(request.user, scope, POS_ACTIONS)
            # The original handlers also enforce the lease, stock, proof and payment
            # rules. Force their walk-in-only path even for a business owner.
            request.operational_access = {"use_pos"}
            response = legacy(request, *args, **kwargs)
            add_never_cache_headers(response)
            return response
    return dispatch
