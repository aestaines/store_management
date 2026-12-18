"""Personnel permission configuration only; not an operational authorization API.

Do not use this resolver to bypass tenant, branch, account or middleware checks.
"""
from .roles import ROLE_PERMISSIONS, MANAGER, CASHIER, INVENTORY, PURCHASING, ACCOUNTANT
from .models import PersonnelPermissionOverride

STAFF_ROLES = (MANAGER, CASHIER, INVENTORY, PURCHASING, ACCOUNTANT)
# Explicitly exclude administrative and regulatory capabilities.
ELIGIBLE_CODES = frozenset({
    "view_dashboard", "use_pos", "apply_discounts", "view_products",
    "manage_products", "view_cost_price", "view_inventory", "manage_inventory",
    "receive_stock", "manage_suppliers", "manage_purchases", "approve_purchases",
    "manage_customers", "view_sales", "manage_sales_returns", "manage_expenses",
    "view_reports", "view_financial_reports", "verify_payment_proofs",
})


def configured_permissions(membership):
    """Return configured permissions, including for pending staff, for review only."""
    if membership.role not in STAFF_ROLES:
        return frozenset()
    result = set(ROLE_PERMISSIONS[membership.role]) & ELIGIBLE_CODES
    for code, decision in membership.permission_overrides.values_list("code", "decision"):
        if code not in ELIGIBLE_CODES:
            continue
        if decision == PersonnelPermissionOverride.Decision.ALLOW:
            result.add(code)
        else:
            result.discard(code)
    return frozenset(result)
