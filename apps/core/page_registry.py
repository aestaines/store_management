"""Trusted page definitions. Shadow registry only: never grants access."""
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class Page:
    key: str
    module: str
    label: str
    routes: tuple[str, ...]
    slug: str | None = None


_REPORTS = (
    ("sales-summary", "Sales summary"),
    ("sales-by-product", "Sales by product"),
    ("sales-by-category", "Sales by category"),
    ("sales-by-cashier", "Sales by cashier"),
    ("sales-by-payment", "Sales by payment method"),
    ("stock-current", "Current stock"),
    ("low-stock", "Low-stock products"),
    ("out-of-stock", "Out-of-stock products"),
    ("inventory-valuation", "Inventory valuation"),
    ("stock-movements", "Stock movements"),
    ("expiring", "Expiring products"),
    ("damaged", "Damaged and expired goods"),
    ("purchase-history", "Purchase history"),
    ("supplier-purchases", "Purchases by supplier"),
    ("supplier-balances", "Outstanding supplier balances"),
    ("profit-and-loss", "Profit and loss"),
)

PAGES = (
    Page("dashboard.home", "aes.platform.dashboard", "Dashboard", ("dashboard:index",)),
    Page("catalog.products", "aes.retail.catalog", "Products", (
        "catalog:product_list",
        "catalog:product_bulk_status",
        "catalog:product_create",
        "catalog:product_import",
        "catalog:product_import_template",
        "catalog:product_export_pdf",
        "catalog:product_export",
        "catalog:product_detail",
        "catalog:product_edit",
        "catalog:product_toggle",
        "catalog:product_conversion_create",
        "catalog:variant_create",
        "catalog:variant_edit",
        "catalog:variant_toggle",
        "catalog:barcode_create",
        "catalog:barcode_delete",
        "catalog:variant_label",
    )),
    Page("settings.catalog.categories", "aes.retail.catalog", "Categories", (
        "catalog:category_list",
        "catalog:category_create",
        "catalog:category_edit",
        "catalog:category_toggle",
        "catalog:category_delete",
    )),
    Page("settings.catalog.subcategories", "aes.retail.catalog", "Subcategories", (
        "catalog:subcategory_list",
        "catalog:subcategory_create",
        "catalog:subcategory_edit",
        "catalog:subcategory_toggle",
        "catalog:subcategory_delete",
    )),
    Page("settings.catalog.brands", "aes.retail.catalog", "Brands", (
        "catalog:brand_list",
        "catalog:brand_create",
        "catalog:brand_edit",
        "catalog:brand_delete",
    )),
    Page("settings.catalog.units", "aes.retail.catalog", "Units", (
        "catalog:unit_list",
        "catalog:unit_create",
        "catalog:unit_edit",
        "catalog:unit_delete",
    )),
    Page("settings.catalog.conversions", "aes.retail.catalog", "Unit conversions", (
        "catalog:conversion_create",
    )),
    Page("catalog.product_cleanup", "aes.retail.catalog", "Product cleanup", (
        "catalog:product_cleanup",
        "catalog:product_cleanup_confirm",
        "catalog:product_cleanup_execute",
    )),
    Page("inventory.overview", "aes.retail.inventory", "Stock overview", (
        "inventory:overview",
    )),
    Page("inventory.movements", "aes.retail.inventory", "Stock movements", (
        "inventory:movement_list",
    )),
    Page("inventory.adjustments", "aes.retail.inventory", "Stock adjustments", (
        "inventory:adjust",
    )),
    Page("inventory.transfers", "aes.retail.inventory", "Stock transfers", (
        "inventory:transfer_list",
        "inventory:transfer_create",
        "inventory:transfer_detail",
    )),
    Page("inventory.counts", "aes.retail.inventory", "Stock counts", (
        "inventory:count_list",
        "inventory:count_create",
        "inventory:count_detail",
    )),
    Page("inventory.expiry", "aes.retail.inventory", "Expiration tracking", (
        "inventory:expiry",
        "inventory:expiry_export",
    )),
    Page("reports.index", "aes.retail.reports", "Reports", ("reports:index",)),
    *(Page("reports." + slug, "aes.retail.reports", label, ("reports:report",), slug)
      for slug, label in _REPORTS),
)


def build_indexes(pages):
    by_key, by_route = {}, {}
    for page in pages:
        if not page.key or not page.routes or page.key in by_key:
            raise ValueError("Invalid or duplicate page: " + page.key)
        by_key[page.key] = page
        for route in page.routes:
            selector = (route, page.slug)
            if selector in by_route:
                raise ValueError("Duplicate page route: " + route)
            if any(r == route and (s is None or page.slug is None) for r, s in by_route):
                raise ValueError("Ambiguous page route: " + route)
            by_route[selector] = page
    return MappingProxyType(by_key), MappingProxyType(by_route)


BY_KEY, BY_ROUTE = build_indexes(PAGES)


def page_for_route(route, *, slug=None):
    """Return an exact registered page or None; callers must not treat None as allow."""
    return BY_ROUTE.get((route, slug))
