"""Permission policy for business-owned catalog definitions."""
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from .action_registry import CONFIG_ACTIONS, CATALOG, action_for
from .authorization_scope import valid_scope_id
from .combined_authorization import resolve_combined_actions
from .models import PageRoute
from .operational_workspace import require_operational_workspace
from .page_registry import page_for_route
from .route_action_registry import CONFIG_ROUTES, action_for_route
from .runtime_authorization import authorized_runtime_transaction

PRODUCT_TOOLS = {
    "product_import": ("import",),
    "product_import_template": ("download_template",),
    "product_export": ("export",),
    "product_export_pdf": ("print",),
    "product_bulk_status": ("bulk_activate", "bulk_deactivate"),
    "product_conversion_create": ("create", "delete"),
}


def tool_contracts():
    return [action_for(CATALOG, "weighing", "print")] + [
            action_for(CATALOG, "product_conversions" if name == "product_conversion_create" else "products", code)
            for name, codes in PRODUCT_TOOLS.items() for code in codes]


VARIANT_ACTIONS = {
    "create": ("variant_create", "variants", "create"),
    "edit": ("variant_edit", "variants", "update"),
    "activate": ("variant_toggle", "variants", "activate"),
    "deactivate": ("variant_toggle", "variants", "deactivate"),
    "add_code": ("barcode_create", "barcodes", "create"),
    "remove_code": ("barcode_delete", "barcodes", "delete"),
    "print": ("variant_label", "labels", "print"),
}
VARIANT_ROUTES = frozenset(route for route, _, _ in VARIANT_ACTIONS.values())


def variant_contracts():
    return [action_for(CATALOG, resource, action) for _, resource, action in VARIANT_ACTIONS.values()]


TOOLS = {
    "catalog:category_list": "Group products and set SKU prefixes.",
    "catalog:subcategory_list": "Organize products within a category.",
    "catalog:brand_list": "Maintain the brands used in your catalog.",
    "catalog:unit_list": "Set abbreviations and fractional quantity rules.",
    "catalog:conversion_list": "Define how cases, packs and individual units relate.",
}
ROUTES = frozenset(r[0] for r in CONFIG_ROUTES)
PAGES = frozenset(page_for_route(r).key for r in ROUTES)


def enabled():
    return (settings.ERP_CATALOG_CONFIG_ENABLED and settings.ERP_BUSINESS_WORKSPACE_ENABLED
            and settings.ERP_CATALOG_PRODUCTS_PILOT_ENABLED)


def synchronized(page):
    rows = PageRoute.objects.filter(page_id=page.key, page__module_id=CATALOG,
                                    page__is_active=True).values_list("route_name", "slug")
    return set(rows) == {(name, "") for name in page.routes}


def contracts(resource, action):
    base = action_for(CATALOG, resource, "view")
    return (base,) if action == "view" else (base, action_for(CATALOG, resource, action))


def visible(user, scope, route, action="view"):
    if not enabled() or not scope or not scope.branch_id or route not in TOOLS:
        return False
    page = page_for_route(route)
    resource = action_for_route(route, "GET").resource
    return synchronized(page) and resolve_combined_actions(
        actor=user, business_id=scope.business_id, branch_id=scope.branch_id,
        page_key=page.key, contracts=contracts(resource, action)).granted


def dispatch(request, route, args, kwargs):
    scope = current_workspace(request.user, request.session)
    contract = action_for_route(route, request.method)
    if (not scope or not scope.branch_id or not request.resolver_match
            or request.resolver_match.view_name != route or not contract or args
            or set(kwargs) != (set() if contract.action in ("view", "create") else {"pk"})
            or ("pk" in kwargs and not valid_scope_id(kwargs["pk"]))
            or (set(request.GET) | set(request.POST)) & {
                "business", "business_id", "business_entity", "business_entity_id",
                "store", "store_id", "branch", "branch_id", "warehouse", "warehouse_id"}):
        raise PermissionDenied
    if request.method == "POST" and (request.POST.getlist("workspace_revision") != [scope.revision]
            or any(len(request.POST.getlist(k)) != 1 for k in request.POST)):
        raise PermissionDenied
    page = page_for_route(route)
    with authorized_runtime_transaction(actor=request.user, business_id=scope.business_id,
                                        branch_id=scope.branch_id, page_key=page.key,
                                        contracts=contracts(contract.resource, contract.action)):
        if (not synchronized(page)
                or require_operational_workspace(request, revision=scope.revision) != scope):
            raise PermissionDenied
        from apps.catalog.configuration import handle
        response = handle(request, scope, contract, kwargs.get("pk"))
        add_never_cache_headers(response)
        return response
