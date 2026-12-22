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
