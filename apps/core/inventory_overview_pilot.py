"""Opt-in live read-only inventory overview.

No legacy permission or scope fallback is allowed while the pilot is enabled.
Other inventory routes are not activated by this pilot.
"""

from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace

from .combined_authorization import resolve_combined_actions
from .decorators import access_required
from .models import PageRoute
from .operational_workspace import require_operational_workspace
from .page_registry import page_for_route
from .route_action_registry import action_for_route
from .runtime_authorization import authorized_runtime_transaction

ROUTE = "inventory:overview"
PAGE = "inventory.overview"


def enabled():
    return getattr(settings, "ERP_INVENTORY_OVERVIEW_PILOT_ENABLED", False) is True


def _contract(method):
    definition = page_for_route(ROUTE)
    contract = action_for_route(ROUTE, method)
    if definition is None or definition.key != PAGE or contract is None:
        raise PermissionDenied("Unknown inventory operation.")
    return definition, contract


def _route_synchronized(definition):
    return PageRoute.objects.filter(
        route_name=ROUTE,
        slug="",
        page_id=PAGE,
        page__is_active=True,
        page__module_id=definition.module,
    ).exists()


def overview_visible(actor, workspace):
    """Navigation only: the view repeats every security check."""
    if not enabled() or workspace is None or workspace.branch_id is None:
        return False
    definition, contract = _contract("GET")
    if not _route_synchronized(definition):
        return False
    return resolve_combined_actions(
        actor=actor,
        business_id=workspace.business_id,
        branch_id=workspace.branch_id,
        page_key=PAGE,
        contracts=(contract,),
    ).granted


def inventory_overview_access(view):
    legacy = access_required("accounts.view_inventory")(view)

    @wraps(view)
    @login_required
    def guarded(request, *args, **kwargs):
        if not enabled():
            return legacy(request, *args, **kwargs)

        match = getattr(request, "resolver_match", None)
        if (
            match is None or match.view_name != ROUTE or match.kwargs
            or request.method not in ("GET", "HEAD")
        ):
            raise PermissionDenied("Unreviewed inventory operation.")

        workspace = current_workspace(request.user, request.session)
        if workspace is None or workspace.branch_id is None:
            raise PermissionDenied("Select an assigned operational branch.")

        definition, contract = _contract(request.method)
        with authorized_runtime_transaction(
            actor=request.user,
            business_id=workspace.business_id,
            branch_id=workspace.branch_id,
            page_key=PAGE,
            contracts=(contract,),
        ):
            if not _route_synchronized(definition):
                raise PermissionDenied("Inventory route unavailable.")
            # Recheck explicit branch eligibility under the tenant lock.
            validated = require_operational_workspace(
                request, revision=workspace.revision,
            )
            if validated != workspace:
                raise PermissionDenied("Operational workspace changed.")
            request.inventory_overview_workspace = validated
            response = view(request, *args, **kwargs)
            add_never_cache_headers(response)
            return response

    return guarded
