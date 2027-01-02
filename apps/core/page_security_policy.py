"""Conservative review classification; not a live authorization switch."""
from enum import Enum

from .page_registry import BY_KEY


class PageSecurity(str, Enum):
    OPERATIONAL = "operational"
    SENSITIVE = "sensitive"
    OWNER_CONTROLLED = "owner_controlled"
    REVIEW_REQUIRED = "review_required"


# Candidate classifications do not certify route or object-level safety.
_OPERATIONAL = frozenset({
    "dashboard.home", "pos.checkout", "sales.kitchen", "sales.held", "sales.transactions",
    "catalog.products", "inventory.overview", "inventory.movements",
    "inventory.expiry", "purchases.orders", "purchasing.suppliers",
    "business.customers", "business.collaboration", "reports.index", "commerce.preparation",
})
_SENSITIVE = frozenset({
    "sales.regulatory",
    "settings.catalog.categories", "settings.catalog.subcategories", "settings.catalog.brands",
    "settings.catalog.units", "settings.catalog.conversions",
    "sales.returns", "sales.payment_verification", "purchases.approvals",
    "purchases.receiving", "purchases.payments", "purchases.returns",
    "inventory.adjustments", "inventory.transfers", "inventory.counts",
    "business.promotions", "business.expenses", "settings.expense_categories", "reports.promotions",
    "administration.audit", "treasury.funds", "treasury.expenses", "obligations.payables", "obligations.receivables", "commerce.requests", "commerce.delivery",
})
_OWNER_CONTROLLED = frozenset({
    "organization.structure", "organization.appointments",
    "administration.personnel", "administration.business_users",
    "settings.branches", "settings.warehouses", "settings.terminals", "settings.printers",
    "settings.regulatory", "settings.invoice_series",
    "catalog.product_cleanup",
})


def security_classification(page_key):
    if not isinstance(page_key, str) or page_key not in BY_KEY:
        return PageSecurity.REVIEW_REQUIRED
    if page_key in _OWNER_CONTROLLED:
        return PageSecurity.OWNER_CONTROLLED
    if page_key in _OPERATIONAL:
        return PageSecurity.OPERATIONAL
    if page_key in _SENSITIVE or page_key.startswith("reports."):
        return PageSecurity.SENSITIVE
    return PageSecurity.REVIEW_REQUIRED
