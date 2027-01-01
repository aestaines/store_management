"""Opt-in sales workspace with explicit permissions for return requests and decisions."""
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from .action_registry import SALES, action_for
from .authorization_scope import valid_scope_id
from .combined_authorization import resolve_combined_actions
from .models import PageRoute
from .operational_workspace import require_operational_workspace
from .page_registry import page_for_route
from .route_action_registry import action_for_route
from .runtime_authorization import authorized_runtime_transaction

TOOLS = {
    "sales:approvals": "Prepare and review regulatory approvals for invoice series.",
    "sales:sale_list": "Find receipts and review sold items.",
    "sales:kitchen": "Prepare paid orders and confirm pickup.",
    "sales:hold_list": "Check carts on hold at this branch.",
    "sales:return_list": "Review returned items and refund amounts.",
    "sales:payment_proof_list": "Track the verification status of digital payments.",
    "sales:invoice_series_list": "Review invoice ranges for this business and branch.",
}
PARENTS = {"sales:sale_detail": "sales:sale_list", "sales:return_detail": "sales:return_list"}
PARENTS.update(dict.fromkeys(("sales:receipt_copy", "sales:receipt_reprint", "sales:invoice_pdf"), "sales:sale_list"))
RETURN_ROUTES = {"sales:return_start", "sales:return_create"}
PROOF_ROUTES = {"sales:payment_proof_" + name for name in ("detail", "image", "approve", "reject")}
PARENTS.update(dict.fromkeys(("sales:kitchen_prepare", "sales:kitchen_claim"), "sales:kitchen"))
PARENTS.update(dict.fromkeys(PROOF_ROUTES, "sales:payment_proof_list"))
ROUTES = frozenset(("sales:approval_new", "sales:approval_edit", "sales:approval_action", "sales:approval_series", *TOOLS, *PARENTS, *RETURN_ROUTES, "sales:invoice_series_create"))
PAGES = frozenset(page_for_route(name).key for name in TOOLS)


def enabled():
    return settings.ERP_BUSINESS_WORKSPACE_ENABLED and settings.ERP_STORE_SALES_READ_ENABLED


def synchronized(route):
    page = page_for_route(route)
    names = {route, PARENTS.get(route, route)}
    return PageRoute.objects.filter(
        route_name__in=names, slug="", page_id=page.key, page__is_active=True,
        page__module_id=SALES,
    ).count() == len(names)


def visible(actor, workspace, route, *, branch_wide=False):
    if not enabled() or not workspace or not workspace.branch_id or route not in ROUTES:
        return False
    contract = action_for_route(route, "GET")
    if not contract or not synchronized(route):
        return False
    contracts = [contract]
    if branch_wide:
        extra = action_for(SALES, contract.resource, "view_branch")
        if not extra:
            return False
        contracts.append(extra)
    return resolve_combined_actions(
        actor=actor, business_id=workspace.business_id, branch_id=workspace.branch_id,
        page_key=page_for_route(route).key, contracts=tuple(contracts),
    ).granted


def sales_view(route, legacy):
    """Protect every endpoint on the five pilot pages, including direct URLs."""
    @wraps(legacy)
    @login_required
    def dispatch(request, *args, **kwargs):
        if not enabled():
            return legacy(request, *args, **kwargs)
        if route in {"sales:invoice_series_detail", "sales:invoice_series_action"}:
            from apps.sales.workspace_invoice import review
            if (args or not request.resolver_match or request.resolver_match.view_name != route
                    or not valid_scope_id(kwargs.get("pk"))):
                raise PermissionDenied
            return review(request, route, **kwargs)
        if route == "sales:invoice_series_create":
            from apps.sales.workspace_invoice import draft
            if args or kwargs or request.method not in {"GET", "HEAD", "POST"} or request.resolver_match.view_name != route:
                raise PermissionDenied
            return draft(request)
        if route in PROOF_ROUTES:
            from apps.sales.workspace_proofs import dispatch_proof
            return dispatch_proof(request, route, args, kwargs)
        if route in RETURN_ROUTES:
            from apps.sales.workspace_returns import dispatch_return
            return dispatch_return(request, route, args, kwargs)
        if (route not in ROUTES or request.method not in {"GET", "HEAD"} or args
                or not request.resolver_match or request.resolver_match.view_name != route
                or set(kwargs) != ({"pk"} if route in PARENTS else set())
                or ("pk" in kwargs and not valid_scope_id(kwargs["pk"]))):
            raise PermissionDenied
        if any(len(request.GET.getlist(key)) != 1 for key in request.GET):
            raise PermissionDenied
        if set(request.GET).intersection({
            "business", "business_id", "branch", "branch_id", "store", "store_id",
            "warehouse", "warehouse_id", "cashier_id", "user_id",
        }):
            raise PermissionDenied
        if "cashier" in request.GET and route != "sales:sale_list":
            raise PermissionDenied
        workspace = current_workspace(request.user, request.session)
        contract = action_for_route(route, request.method)
        if not contract or not workspace or not workspace.branch_id:
            raise PermissionDenied
        with authorized_runtime_transaction(
            actor=request.user, business_id=workspace.business_id, branch_id=workspace.branch_id,
            page_key=page_for_route(route).key, contracts=(contract,),
        ):
            if (not synchronized(route)
                    or require_operational_workspace(request, revision=workspace.revision) != workspace):
                raise PermissionDenied
            from apps.sales.workspace_reads import sales_page
            wide = visible(request.user, workspace, route, branch_wide=True)
            response = sales_page(request, workspace, route, wide, **kwargs)
            add_never_cache_headers(response)
            return response
    return dispatch


def transactions_visible(actor, workspace):
    return visible(actor, workspace, "sales:sale_list")
