"""Canonical links for branch-read pages that have moved to reviewed routes.

This map is only navigation and compatibility routing. The destination view
still enforces the actual page, action, workspace and transaction checks.
"""


def reviewed_branch_reads():
    from apps.catalog.secure_products import enabled as catalog_enabled, products_visible
    from .inventory_overview_pilot import enabled as inventory_enabled, overview_visible

    routes = {}
    if catalog_enabled():
        routes["catalog"] = ("catalog:product_list", "Products", products_visible)
    if inventory_enabled():
        routes["inventory"] = ("inventory:overview", "Stock overview", overview_visible)
    from . import store_sales
    if store_sales.enabled():
        routes["sales"] = ("sales:sale_list", "Transactions", store_sales.transactions_visible)
    from . import store_expenses
    if store_expenses.enabled():
        routes["expenses"] = ("expenses:expense_list", "Expenses", store_expenses.records_visible)
    from . import store_promotions
    if store_promotions.enabled():
        routes["promotions"] = ("promotions:list", "Promotions", store_promotions.offers_visible)
    from . import store_reports
    if store_reports.enabled():
        routes["reports"] = ("reports:index", "Reports", store_reports.visible)
    return routes
