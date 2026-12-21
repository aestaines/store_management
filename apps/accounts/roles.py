"""Roles and module-level permissions.

Roles are Django Groups. Module permissions are custom permissions declared on the
unmanaged `Access` model (no database table). `seed_roles` creates the groups.
"""

SUPER_ADMIN = "Super Administrator"
OWNER = "Store Owner"  # legacy operational group
BUSINESS_OWNER = "Business Owner"  # identity only, never seeded with global grants
MANAGER = "Store Manager"
CASHIER = "Cashier"
INVENTORY = "Inventory Staff"
PURCHASING = "Purchasing Staff"
ACCOUNTANT = "Accountant / Finance Staff"

# Canonical account categories; tenant membership determines business identity.
# Legacy groups remain until their authorization consumers are migrated.
BUSINESS_ADMINISTRATOR = "Business Administrator"
USER = "User"
SYSTEM_ROLE_NAMES = (SUPER_ADMIN, BUSINESS_OWNER, BUSINESS_ADMINISTRATOR, USER)

ROLE_NAMES = [SUPER_ADMIN, OWNER, MANAGER, CASHIER, INVENTORY, PURCHASING, ACCOUNTANT]

MODULE_PERMISSIONS = [
    ("view_dashboard", "Can view the dashboard"),
    ("use_pos", "Can use the POS terminal"),
    ("apply_discounts", "Can apply discounts at the POS"),
    ("view_products", "Can view products and categories"),
    ("manage_products", "Can create and edit products"),
    ("view_cost_price", "Can see product cost prices"),
    ("view_inventory", "Can view stock levels and movements"),
    ("manage_inventory", "Can adjust, transfer and count stock"),
    ("receive_stock", "Can receive goods against purchase orders"),
    ("manage_suppliers", "Can manage suppliers"),
    ("manage_purchases", "Can create and manage purchase orders"),
    ("approve_purchases", "Can approve purchase orders"),
    ("manage_customers", "Can manage customers"),
    ("view_sales", "Can view sales transactions"),
    ("manage_sales_returns", "Can process sales returns and refunds"),
    ("manage_expenses", "Can manage expenses"),
    ("view_reports", "Can view operational reports"),
    ("view_financial_reports", "Can view financial reports"),
    ("view_users", "Can view users and login history"),
    ("manage_users", "Can manage users, roles and permissions"),
    ("manage_settings", "Can change system settings"),
    ("view_audit_logs", "Can view audit logs"),
    ("verify_payment_proofs", "Can view, approve and reject digital payment proofs"),
    ("manage_regulatory_approvals", "Can create and maintain regulatory approval records"),
    ("verify_regulatory_approvals", "Can verify or reject regulatory approval evidence"),
    ("manage_invoice_series", "Can configure, activate, suspend and close invoice series"),
]

ALL_CODENAMES = [code for code, _ in MODULE_PERMISSIONS]

ROLE_PERMISSIONS = {
    SUPER_ADMIN: ALL_CODENAMES,
    OWNER: ALL_CODENAMES,
    MANAGER: [
        "view_dashboard", "use_pos", "apply_discounts", "view_products", "manage_products",
        "view_cost_price", "view_inventory", "manage_inventory", "receive_stock", "manage_suppliers",
        "manage_purchases", "approve_purchases", "manage_customers", "view_sales","verify_payment_proofs",
        "manage_sales_returns", "manage_expenses", "view_reports", "view_users",
    ],
    CASHIER: ["view_dashboard", "use_pos", "apply_discounts", "view_products", "manage_customers", "view_sales"],
    INVENTORY: [
        "view_dashboard", "view_products", "manage_products", "view_inventory", "manage_inventory",
        "receive_stock",
    ],
    PURCHASING: [
        "view_dashboard", "view_products", "view_inventory", "receive_stock", "manage_suppliers",
        "manage_purchases", "view_cost_price",
    ],
    ACCOUNTANT: [
        "view_dashboard", "view_sales", "view_inventory", "manage_expenses", "view_reports",
        "view_financial_reports", "view_cost_price",
    ],
}


# Presentation only. Keep the permission declarations and role defaults independent.
PERMISSION_SECTIONS = {
    "Dashboard": ("view_dashboard",),
    "Point of sale (POS)": ("use_pos", "apply_discounts"),
    "Catalog": ("view_products", "manage_products", "view_cost_price"),
    "Inventory": ("view_inventory", "manage_inventory", "receive_stock"),
    "Suppliers": ("manage_suppliers",),
    "Purchases": ("manage_purchases", "approve_purchases"),
    "Customers": ("manage_customers",),
    "Sales": ("view_sales", "manage_sales_returns", "verify_payment_proofs"),
    "Expenses": ("manage_expenses",),
    "Reports": ("view_reports", "view_financial_reports"),
    "Users and roles": ("view_users", "manage_users"),
    "Settings": ("manage_settings",),
    "Audit logs": ("view_audit_logs",),
    "Regulatory approvals": ("manage_regulatory_approvals", "verify_regulatory_approvals"),
    "Invoice series": ("manage_invoice_series",),
}
