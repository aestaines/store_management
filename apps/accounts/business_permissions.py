"""Explicit delegable business capabilities; no global Django group grants.

This catalog is a foundation for tenant-specific permission storage and checks.
It does not grant access or replace existing operational authorization.
"""

from enum import Enum


class BusinessPermission(str, Enum):
    VIEW_SETTINGS = "settings.view"
    MANAGE_BRANCHES = "branches.manage"
    MANAGE_WAREHOUSES = "warehouses.manage"
    MANAGE_TERMINALS = "terminals.manage"
    MANAGE_PERSONNEL = "personnel.manage"
    MANAGE_STAFF_ACCESS = "staff_access.manage"
    VIEW_INVENTORY = "inventory.view"
    ADJUST_STOCK = "inventory.adjust"
    TRANSFER_STOCK = "inventory.transfer"
    MANAGE_PURCHASES = "purchases.manage"
    MANAGE_SUPPLIERS = "suppliers.manage"
    VIEW_SALES = "sales.view"
    APPROVE_RETURNS = "sales.approve_returns"
    MANAGE_CATALOG = "catalog.manage"
    MANAGE_PRICING = "pricing.manage"
    MANAGE_PROMOTIONS = "promotions.manage"
    MANAGE_EXPENSES = "expenses.manage"
    VERIFY_PAYMENTS = "payments.verify"
    VIEW_REPORTS = "reports.view"
    EXPORT_REPORTS = "reports.export"
    VIEW_READINGS = "readings.view"
    CLOSE_REGISTER = "readings.close"
    VIEW_AUDIT = "audit.view"
    MANAGE_REGULATORY = "regulatory.manage"


DELEGABLE_PERMISSIONS = frozenset(permission.value for permission in BusinessPermission)


def is_delegable_business_permission(code):
    """Reject unknown and owner-only actions; membership alone grants nothing."""
    return isinstance(code, str) and code in DELEGABLE_PERMISSIONS
