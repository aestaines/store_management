"""Each entry names a restricted handler and its required deployed module contract."""
# code -> (manifest action, staff-facing label, expected manifest permission)
ACTIONS = {}
CONTRACTS = {}
REQUIRES = {}
READS = {}


def register(code, key, label, permission, *, requires=None, listing=False):
    ACTIONS[code] = (key, label)
    CONTRACTS[code] = "accounts." + permission if permission else None
    if requires:
        REQUIRES[code] = requires
    if listing:
        READS[key.split(".")[2]] = code


register("view_dashboard", "aes.platform.dashboard.view", "Dashboard", "view_dashboard")
register("use_pos", "aes.retail.pos.open", "POS checkout", "use_pos")
register("apply_discounts", "aes.retail.pos.discount", "Manual discounts", "apply_discounts", requires="use_pos")
register("hold_sale", "aes.retail.pos.hold", "Hold a walk-in sale", "use_pos", requires="use_pos")
register("resume_sale", "aes.retail.pos.resume", "Resume own held sales", "use_pos", requires="use_pos")
register("view_products", "aes.retail.catalog.view", "View products", "view_products", listing=True)
register("view_cost_price", "aes.retail.catalog.view_cost", "View unit costs", "view_cost_price", requires="view_products")
register("view_inventory", "aes.retail.inventory.view", "View stock", "view_inventory", listing=True)
register("adjust_stock", "aes.retail.inventory.adjust", "Adjust stock", "manage_inventory", requires="view_inventory")
register("transfer_stock", "aes.retail.inventory.transfer", "Transfer within branch", "manage_inventory", requires="view_inventory")
register("start_count", "aes.retail.inventory.count", "Start a physical count", "manage_inventory", requires="view_inventory")
register("view_sales", "aes.retail.sales.view", "View sales", "view_sales", listing=True)
register("view_promotions", "aes.retail.promotions.view", "View branch promotions", "view_products", listing=True)
register("view_suppliers", "aes.retail.suppliers.manage", "View suppliers on branch orders", "manage_suppliers", listing=True)
register("view_purchases", "aes.retail.purchases.manage", "View purchase orders", "manage_purchases", listing=True)
register("submit_purchase", "aes.retail.purchases.manage", "Submit draft orders", "manage_purchases", requires="view_purchases")
register("approve_purchases", "aes.retail.purchases.approve", "Approve pending orders", "approve_purchases", requires="view_purchases")
register("view_customers", "aes.retail.customers.manage", "View customer names on branch sales", "manage_customers", listing=True)
register("view_expenses", "aes.retail.expenses.manage", "View expenses", "manage_expenses", listing=True)
register("create_expense", "aes.retail.expenses.manage", "Add expenses", "manage_expenses", requires="view_expenses")
register("edit_own_expense", "aes.retail.expenses.manage", "Edit own expenses", "manage_expenses", requires="view_expenses")
register("view_reports", "aes.retail.reports.view", "View daily sales totals", "view_reports", listing=True)
register("export_sales_summary", "aes.retail.reports.export", "Export daily totals to CSV", None, requires="view_reports")

PRIMARY = {"view_dashboard", "use_pos", "apply_discounts", "hold_sale", "resume_sale"}
