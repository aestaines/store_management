"""Store Management reports. Only reviewed slugs resolve to action contracts."""
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from . import store_inventory, store_purchasing, store_sales, store_expenses
from .action_registry import PURCHASES, SALES, EXPENSES
from .action_registry import INVENTORY, INVENTORY_REPORTS, REPORT_ACTIONS, REPORTS, REVIEWED_REPORTS, action_for
from .combined_authorization import resolve_combined_actions
from .models import PageRoute
from .operational_workspace import require_operational_workspace
from .page_registry import page_for_route
from .runtime_module_security import coordinated_runtime_transaction

PAGES = {slug: page_for_route("reports:report", slug=slug) for slug, _ in REVIEWED_REPORTS}
INVENTORY_SLUGS = frozenset(slug for slug, _ in INVENTORY_REPORTS)
PURCHASE_SOURCES = {
    "purchase-history": "purchases:order_list",
    "supplier-purchases": "purchases:receipt_list",
    "supplier-balances": "purchases:payment_create",
}
EXPENSE_SLUGS = {"expense-summary", "expenses-by-category"}
PROFIT = "profit-and-loss"
TOOLS = {"reports:index": "Review sales, inventory, purchasing and financial results at this branch."}


def enabled():
    return settings.ERP_BUSINESS_WORKSPACE_ENABLED and settings.ERP_STORE_REPORTS_ENABLED


def synchronized(page):
    routes = PageRoute.objects.filter(page_id=page.key, page__module_id=REPORTS, page__is_active=True)
    return set(routes.values_list("route_name", "slug")) == {("reports:report", page.slug)}


def operation(actor, scope, page, export=False):
    resource = page.slug.replace("-", "_")
    codes = ("view", "export") if export else ("view",)
    return dict(actor=actor, business_id=scope.business_id, branch_id=scope.branch_id,
                page_key=page.key, contracts=tuple(action_for(REPORTS, resource, code) for code in codes))


def source_for(slug):
    if slug in {"stock-movements", "damaged"}:
        return "inventory:movement_list", "movements"
    if slug == "expiring":
        return "inventory:expiry", "expiry"
    return "inventory:overview", "stock"


def permitted(actor, scope, page, export=False):
    if not resolve_combined_actions(**operation(actor, scope, page, export)).granted:
        return False
    if page.slug in PURCHASE_SOURCES:
        return store_purchasing.visible(actor, scope, PURCHASE_SOURCES[page.slug])
    if page.slug in EXPENSE_SLUGS or page.slug == PROFIT:
        if not store_expenses.records_visible(actor, scope):
            return False
    if page.slug == PROFIT:
        if not all(store_sales.visible(actor, scope, route, branch_wide=True)
                   for route in ("sales:sale_list", "sales:return_list")):
            return False
    elif page.slug not in INVENTORY_SLUGS:
        return True
    route, resource = source_for(page.slug)
    source = page_for_route(route)
    if not store_inventory.enabled() or not store_inventory.synchronized(route, source):
        return False
    codes = ["view"]
    if page.slug in {"inventory-valuation", PROFIT}:
        codes.append("view_cost")
    if export:
        codes.append("export")
    return resolve_combined_actions(
        actor=actor, business_id=scope.business_id, branch_id=scope.branch_id,
        page_key=source.key, contracts=tuple(action_for(INVENTORY, resource, code) for code in codes),
    ).granted


def owner_dashboard_visible(actor, scope):
    from apps.accounts.business_access import business_administration_role
    return (enabled() and scope and scope.branch_id
            and business_administration_role(actor, scope.business_id) == "owner"
            and synchronized(PAGES[PROFIT]) and permitted(actor, scope, PAGES[PROFIT]))


def available(actor, scope):
    if enabled() and scope and scope.branch_id:
        for slug, page in PAGES.items():
            if synchronized(page) and permitted(actor, scope, page):
                yield slug


def visible(actor, scope):
    return any(available(actor, scope))


def access(*permissions):
    from .decorators import access_any

    def decorate(view):
        legacy = access_any(*permissions)(view)
        listing = view.__name__ == "index"
        route = "reports:index" if listing else "reports:report"

        @wraps(view)
        @login_required
        def dispatch(request, *args, **kwargs):
            if not enabled():
                return legacy(request, *args, **kwargs)
            scope = current_workspace(request.user, request.session)
            if (not scope or not scope.branch_id or request.method != "GET" or args
                    or not request.resolver_match or request.resolver_match.view_name != route
                    or set(kwargs) != (set() if listing else {"slug"})):
                raise PermissionDenied
            if listing:
                # A derived directory contains no totals and grants no access of its own.
                if request.GET or require_operational_workspace(request, revision=scope.revision) != scope:
                    raise PermissionDenied
                request.report_workspace = scope
                request.report_slugs = set(available(request.user, scope))
                if not request.report_slugs:
                    raise PermissionDenied
                response = view(request)
            else:
                page = PAGES.get(kwargs["slug"])
                query = request.GET
                if (not page or any(len(query.getlist(k)) != 1 for k in query)
                        or ("export" in query and query["export"] not in {"csv", "xlsx"})):
                    raise PermissionDenied
                # Lock all source modules together before checking the report and source contracts.
                modules = (REPORTS,)
                if page.slug == PROFIT:
                    modules += (EXPENSES, SALES, INVENTORY)
                elif page.slug in EXPENSE_SLUGS:
                    modules += (EXPENSES,)
                elif page.slug in INVENTORY_SLUGS:
                    modules += (INVENTORY,)
                elif page.slug in PURCHASE_SOURCES:
                    modules += (PURCHASES,)
                if request.user.is_staff or request.user.is_superuser or not request.user.is_active:
                    raise PermissionDenied
                with coordinated_runtime_transaction(scope.business_id, modules):
                    if not permitted(request.user, scope, page, "export" in query):
                        raise PermissionDenied
                    if not synchronized(page) or require_operational_workspace(request, revision=scope.revision) != scope:
                        raise PermissionDenied
                    request.report_workspace = scope
                    request.report_export = "export" in query or permitted(request.user, scope, page, True)
                    if "velocity" in query:
                        stock = PAGES["stock-current"]
                        if (page.slug != "stock-movements" or query["velocity"] != "1"
                                or not synchronized(stock) or not permitted(request.user, scope, stock, "export" in query)):
                            raise PermissionDenied
                        if request.report_export and "export" not in query:
                            request.report_export = permitted(request.user, scope, stock, True)
                    response = view(request, **kwargs)
            add_never_cache_headers(response)
            return response
        return dispatch
    return decorate
