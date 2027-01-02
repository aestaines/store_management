"""Trusted deployment metadata. Permission references never grant access."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Module:
    key: str
    label: str
    route: str
    actions: tuple[tuple[str, str | None], ...]
    requires: tuple[str, ...] = ()
    delegates: tuple[tuple[str, str], ...] = ()
    setup: tuple[str, ...] = ()


@dataclass(frozen=True)
class Plugin:
    key: str
    version: str
    modules: tuple[Module, ...]
    publisher: str
    contract_version: int
    status: str = "released"


SETUP = {
    "business": "Select an active business",
    "branch": "Configure an active branch",
    "warehouse": "Configure an active warehouse for the branch",
    "default_warehouse": "Select a default warehouse for the branch",
    "terminal": "Register an active terminal for the branch",
    "primary_branch": "Assign the operator an active primary branch",
}

BUSINESS = ("business",)
BRANCH = BUSINESS + ("branch",)
WAREHOUSE = BRANCH + ("warehouse",)

PLUGINS = (
    Plugin("aes.platform", "1.1.0", (
        Module("help", "Help & FAQ", "core:help_center", (("view", None),)),
        Module("collaboration", "Mail and chat", "core:communications", (("use", None),), setup=BUSINESS),
        Module("dashboard", "Dashboard", "dashboard:index",
               (("view", "accounts.view_dashboard"),)),
        Module("organization", "Organization", "organization:index",
               (("view", None), ("manage", None)),
               delegates=(("view", "personnel.manage"), ("manage", "personnel.manage")),
               setup=BUSINESS),
        Module("personnel", "Business Users", "accounts:business_user_list",
               (("manage", None), ("manage_access", None)),
               delegates=(("manage", "personnel.manage"), ("manage_access", "staff_access.manage")),
               setup=BUSINESS),
        Module("users", "Platform Users", "accounts:user_list",
               (("view", "accounts.view_users"), ("manage", "accounts.manage_users"))),
        Module("settings", "Settings", "stores:settings", (
            ("view", None), ("manage", "accounts.manage_settings"),
            ("branches", None), ("warehouses", None), ("terminals", None),
            ("regulatory", "accounts.manage_regulatory_approvals"),
            ("verify_regulatory", "accounts.verify_regulatory_approvals"),
        ), delegates=(
            ("view", "settings.view"), ("branches", "branches.manage"),
            ("warehouses", "warehouses.manage"), ("terminals", "terminals.manage"),
            ("regulatory", "regulatory.manage"),
        )),
        Module("obligations", "Financial obligations", "obligations:payables", (("view", None), ("manage", None)),
               requires=("aes.platform.treasury", "aes.retail.purchases", "aes.retail.customers"), setup=BRANCH),
        Module("treasury", "Funds & Treasury", "treasury:index", (("view", None), ("manage", None)), setup=BRANCH),
        Module("audit", "Audit logs", "audit_logs:list",
               (("view", "accounts.view_audit_logs"),), delegates=(("view", "audit.view"),)),
    ), "AESBizNiz Technologies", 1),
    Plugin("aes.retail", "1.1.0", (
        Module("pos", "POS Terminal", "sales:pos", (
            ("open", "accounts.use_pos"), ("discount", "accounts.apply_discounts"),
            ("hold", "accounts.use_pos"), ("resume", "accounts.use_pos"),
        ), requires=("aes.retail.sales", "aes.retail.inventory"),
            setup=WAREHOUSE + ("default_warehouse", "primary_branch", "terminal")),
        Module("catalog", "Catalog", "catalog:product_list", (
            ("view", "accounts.view_products"), ("manage", "accounts.manage_products"),
            ("view_cost", "accounts.view_cost_price"), ("pricing", None),
        ), delegates=(("manage", "catalog.manage"), ("pricing", "pricing.manage")), setup=BUSINESS),
        Module("inventory", "Inventory", "inventory:overview", (
            ("view", "accounts.view_inventory"), ("adjust", "accounts.manage_inventory"),
            ("transfer", "accounts.manage_inventory"), ("count", "accounts.manage_inventory"),
        ), requires=("aes.retail.catalog",), delegates=(
            ("view", "inventory.view"), ("adjust", "inventory.adjust"), ("transfer", "inventory.transfer"),
        ), setup=WAREHOUSE),
        Module("suppliers", "Suppliers", "suppliers:supplier_list",
               (("manage", "accounts.manage_suppliers"),),
               delegates=(("manage", "suppliers.manage"),), setup=BUSINESS),
        Module("purchases", "Purchases", "purchases:order_list", (
            ("manage", "accounts.manage_purchases"), ("approve", "accounts.approve_purchases"),
            ("receive", "accounts.receive_stock"),
        ), requires=("aes.retail.suppliers", "aes.retail.inventory"),
            delegates=(("manage", "purchases.manage"),), setup=WAREHOUSE),
        Module("customers", "Customers", "customers:customer_list",
               (("manage", "accounts.manage_customers"),), setup=BUSINESS),
        Module("sales", "Sales", "sales:sale_list", (
            ("view", "accounts.view_sales"), ("return", "accounts.manage_sales_returns"),
            ("approve_return", None), ("verify_payment", "accounts.verify_payment_proofs"),
            ("invoice_series", "accounts.manage_invoice_series"),
        ), requires=("aes.retail.catalog",), delegates=(
            ("view", "sales.view"), ("approve_return", "sales.approve_returns"),
            ("verify_payment", "payments.verify"),
        ), setup=BRANCH),
        Module("promotions", "Promotions", "promotions:list",
               (("view", "accounts.view_products"), ("manage", "accounts.manage_products")),
               requires=("aes.retail.catalog",), delegates=(("manage", "promotions.manage"),),
               setup=BUSINESS),
        Module("expenses", "Expenses", "expenses:expense_list",
               (("manage", "accounts.manage_expenses"),),
               delegates=(("manage", "expenses.manage"),), setup=BRANCH),
        Module("reports", "Reports", "reports:index", (
            ("view", "accounts.view_reports"), ("financial", "accounts.view_financial_reports"),
            ("export", None), ("readings", None), ("close_register", None),
        ), delegates=(
            ("view", "reports.view"), ("export", "reports.export"),
            ("readings", "readings.view"), ("close_register", "readings.close"),
        ), setup=BUSINESS),
    ), "AESBizNiz Technologies", 1),
    Plugin("aes.commerce", "0.1.0", (
        Module("orders", "E-commerce & Online Ordering", "commerce:queue",
               (("view", None), ("manage", None)),
               requires=("aes.retail.catalog", "aes.retail.customers", "aes.retail.inventory", "aes.retail.sales"),
               setup=WAREHOUSE + ("default_warehouse",)),
        Module("delivery", "Delivery Management", "commerce:delivery",
               (("view", None), ("manage", None)),
               requires=("aes.commerce.orders",), setup=BRANCH),
    ), "AESBizNiz Technologies", 1),
)
