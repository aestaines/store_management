"""Reviewed branch operations beyond Stock overview."""
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from .action_registry import INVENTORY, action_for
from .combined_authorization import resolve_combined_actions
from .inventory_overview_pilot import enabled as overview_enabled
from .operational_workspace import require_operational_workspace
from .page_registry import page_for_route
from .route_action_registry import action_for_route
from .runtime_authorization import authorized_runtime_transaction


TOOLS = {
    "inventory:movement_list": "Review changes to stock and balances by location.",
    "inventory:adjust": "Record a correction, damaged goods or expired stock.",
    "inventory:transfer_list": "Review transfers involving this branch.",
    "inventory:count_list": "Review stock counts and their status.",
    "inventory:expiry": "Find expired batches and upcoming expiration dates.",
}
EXPORT = "inventory:expiry_export"
PARENTS = {
    EXPORT: "inventory:expiry",
    "inventory:count_detail": "inventory:count_list",
    "inventory:count_create": "inventory:count_list",
    "inventory:transfer_detail": "inventory:transfer_list",
    "inventory:transfer_create": "inventory:transfer_list",
}
ROUTES = frozenset(TOOLS) | PARENTS.keys()
COUNT_ACTIONS = {
    "save": ("update",), "submit": ("update",), "approve": ("update", "apply"),
    "return": ("update", "apply"), "cancel": ("cancel",),
}


TRANSFER_ACTIONS = {"request": "request", "approve": "approve", "reject": "approve", "dispatch": "dispatch",
                    "receive": "receive", "report": "receive", "confirm": "approve"}


def transfer_contract(action):
    if action not in TRANSFER_ACTIONS:
        raise PermissionDenied
    return action_for(INVENTORY, "transfers", TRANSFER_ACTIONS[action])


def requesting(request):
    return request.GET.getlist("mode") == ["request"]


def count_contracts(action):
    if action not in COUNT_ACTIONS:
        raise PermissionDenied
    return tuple(action_for(INVENTORY, "counts", code) for code in COUNT_ACTIONS[action])


def reporting_contracts():
    return tuple(action_for(INVENTORY, resource, code) for resource, code in (
        ("stock", "view_cost"), ("stock", "export"), ("movements", "export"),
    ))


def report_allowed(request, resource, code):
    # Called inside the overview or movements runtime transaction.
    return report_visible(request.user, getattr(request, "inventory_overview_workspace", None), resource, code)


def report_visible(actor, workspace, resource, code):
    if not workspace or not enabled():
        return False
    contract = action_for(INVENTORY, resource, code)
    if contract not in reporting_contracts():
        return False
    return resolve_combined_actions(
        actor=actor, business_id=workspace.business_id, branch_id=workspace.branch_id,
        page_key="inventory.overview" if resource == "stock" else "inventory.movements",
        contracts=(action_for(INVENTORY, resource, "view"), contract),
    ).granted


ADJUSTMENT_ACTIONS = ("request", "approve", "view")


def adjustment_contract(code):
    if code == "direct":
        return action_for(INVENTORY, "stock", "adjust")
    if code not in ADJUSTMENT_ACTIONS:
        raise PermissionDenied
    return action_for(INVENTORY, "adjustments", code)


def adjustment_allowed(actor, workspace, code):
    if not enabled() or not workspace or not workspace.branch_id:
        return False
    page = page_for_route("inventory:adjust")
    return synchronized("inventory:adjust", page) and resolve_combined_actions(
        actor=actor, business_id=workspace.business_id, branch_id=workspace.branch_id,
        page_key=page.key, contracts=(adjustment_contract(code),),
    ).granted


def adjustment_access(request, workspace):
    modes = request.GET.getlist("mode")
    if len(modes) > 1 or request.method not in ("GET", "POST"):
        raise PermissionDenied
    mode = modes[0] if modes else ""
    if request.method == "POST":
        if mode != "request" and ("intent" in request.POST or "draft_version" in request.POST):
            raise PermissionDenied
        if mode != "history" and "decision" in request.POST:
            raise PermissionDenied
    if mode == "request":
        return "request"
    if mode == "history" and request.method == "POST":
        action = request.POST.get("decision")
        if action == "add_reason" and "waste" in request.GET:
            return "approve"
        if action in ("approve", "reject"):
            return "approve"
        if action in ("cancel", "submit", "acknowledge"):
            return "request"
        raise PermissionDenied
    if mode == "history" or (not mode and request.method == "GET" and "lookup" not in request.GET):
        for code in ("direct", *ADJUSTMENT_ACTIONS):
            if adjustment_allowed(request.user, workspace, code):
                return code
        raise PermissionDenied
    if mode in ("", "expiry"):
        return "direct"
    raise PermissionDenied


def reviewed_keys():
    keys = {c.key for route in ROUTES for c in operation(route, "GET")[1]}
    keys.update(adjustment_contract(a).key for a in ADJUSTMENT_ACTIONS)
    keys.update(c.key for c in reporting_contracts())
    keys.update(transfer_contract(a).key for a in TRANSFER_ACTIONS)
    return keys | {c.key for action in COUNT_ACTIONS for c in count_contracts(action)}


def enabled():
    return (getattr(settings, "ERP_STORE_INVENTORY_ENABLED", False)
            and settings.ERP_BUSINESS_WORKSPACE_ENABLED and overview_enabled())


def operation(route, method):
    if route not in ROUTES:
        raise PermissionDenied
    page = page_for_route(route)
    contract = action_for_route(route, method)
    if not page or not contract:
        raise PermissionDenied
    contracts = (contract,)
    if route in PARENTS:
        parent = action_for_route(PARENTS[route], "GET")
        if contract != parent:
            contracts = (parent, contract)
    return page, contracts


def synchronized(route, page):
    from .models import PageRoute
    names = {route, PARENTS.get(route, route)}
    if route in {"inventory:count_create", "inventory:transfer_create"}:
        names.add(route.replace("_create", "_detail"))
    for name in names:
        if not PageRoute.objects.filter(
            route_name=name, slug="", page_id=page.key, page__is_active=True,
            page__module_id=page.module,
        ).exists():
            return False
    return True


def visible(actor, workspace, route, *, count_action=None, transfer_action=None):
    if not enabled() or not workspace or not workspace.branch_id:
        return False
    page, contracts = operation(route, "GET")
    if transfer_action:
        page, contracts = operation("inventory:transfer_detail", "GET")
        contracts += (transfer_contract(transfer_action),)
    if count_action:
        contracts += count_contracts(count_action)
    return synchronized(route, page) and resolve_combined_actions(
        actor=actor, business_id=workspace.business_id, branch_id=workspace.branch_id,
        page_key=page.key, contracts=contracts,
    ).granted


def inventory_access(route, permission):
    from .decorators import access_required

    def decorate(view):
        legacy = access_required(permission)(view)

        @wraps(view)
        @login_required
        def dispatch(request, *args, **kwargs):
            if not enabled():
                return legacy(request, *args, **kwargs)
            detail = route in {"inventory:count_detail", "inventory:transfer_detail"}
            if (not request.resolver_match or request.resolver_match.view_name != route
                    or args or set(kwargs) != ({"pk"} if detail else set())):
                raise PermissionDenied
            if route == "inventory:transfer_create" and "mode" in request.GET and not requesting(request):
                raise PermissionDenied
            if route == "inventory:transfer_create" and requesting(request):
                if request.method not in ("GET", "POST"):
                    raise PermissionDenied
                page, contracts = operation("inventory:transfer_detail", "GET")
                contracts += (transfer_contract("request"),)
            elif route == "inventory:transfer_detail" and request.method == "POST":
                action = request.POST.get("action")
                if action == "request" or request.GET:
                    raise PermissionDenied
                page, contracts = operation(route, "GET")
                contracts += (transfer_contract(action),)
            elif route == "inventory:count_detail" and request.method == "POST":
                actions = request.POST.getlist("action")
                if len(actions) != 1:
                    raise PermissionDenied
                page, contracts = operation(route, "GET")
                contracts += count_contracts(actions[0])
            else:
                page, contracts = operation(route, request.method)
            workspace = current_workspace(request.user, request.session)
            if not workspace or not workspace.branch_id:
                raise PermissionDenied
            if request.method == "POST":
                if request.POST.getlist("workspace_revision") != [workspace.revision]:
                    raise PermissionDenied("Workspace changed. Reopen the form.")
                if route in {"inventory:adjust", "inventory:count_create"}:
                    if request.POST.getlist("store") != [str(workspace.branch_id)]:
                        raise PermissionDenied
                if route == "inventory:transfer_create":
                    key = "to_store" if requesting(request) else "from_store"
                    if request.POST.getlist(key) != [str(workspace.branch_id)]:
                        raise PermissionDenied
                for key in request.POST:
                    if route == "inventory:transfer_create" and key in {"variant", "quantity"}:
                        continue
                    if len(request.POST.getlist(key)) > 1:
                        raise PermissionDenied
            if route == "inventory:adjust":
                code = adjustment_access(request, workspace)
                request.adjustment_access = code
                contracts = (adjustment_contract(code),)
            with authorized_runtime_transaction(
                actor=request.user, business_id=workspace.business_id,
                branch_id=workspace.branch_id, page_key=page.key, contracts=contracts,
            ):
                if not synchronized(route, page) or require_operational_workspace(
                    request, revision=workspace.revision,
                ) != workspace:
                    raise PermissionDenied
                request.inventory_overview_workspace = workspace
                response = view(request, **kwargs)
                add_never_cache_headers(response)
                return response

        return dispatch
    return decorate
