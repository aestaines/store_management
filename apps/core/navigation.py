"""Sidebar definition. Items show only when the user holds one of the listed permissions.

`match` holds url-name prefixes ("namespace:name") that mark the item as active.
"""
from django.urls import reverse

P = "accounts."

NAVIGATION = [
    {"label": "Dashboard", "icon": "fa-gauge-high", "url": "dashboard:index",
     "perms": [P + "view_dashboard"], "match": ["dashboard:"]},
    {"label": "POS Terminal", "icon": "fa-cash-register", "url": "sales:pos",
     "perms": [P + "use_pos"], "match": ["sales:pos"], "cta": True},
    {"label": "Help & FAQ", "icon": "fa-circle-question", "url": "core:help_center",
     "perms": [], "match": ["core:help_center"]},

    {"section": "Sales", "menu_code": "group-sales", "items": [
        {"label": "Transactions", "icon": "fa-receipt", "url": "sales:sale_list",
         "perms": [P + "view_sales"], "match": ["sales:sale", "sales:receipt"]},
        {"label": "Kitchen queue", "icon": "fa-utensils", "url": "sales:kitchen",
         "perms": [], "match": ["sales:kitchen"]},
        {"label": "Held sales", "icon": "fa-pause", "url": "sales:hold_list",
         "perms": [P + "use_pos"], "match": ["sales:hold"]},
        {"label": "Sales returns", "icon": "fa-rotate-left", "url": "sales:return_list",
         "perms": [P + "manage_sales_returns"], "match": ["sales:return"]},
        {"label": "Regulatory approvals", "icon": "fa-file-circle-check", "url": "sales:approvals",
         "perms": [], "match": ["sales:approval"]},
        {"label": "Invoice Series", "icon": "fa-file-invoice",
            "url": "sales:invoice_series_list",
            "perms": [P + "manage_invoice_series"],
            "match": ["sales:invoice_series"]},
        {"label": "Payment Proofs", "icon": "fa-file-circle-check",
            "url": "sales:payment_proof_list",
            "perms": [P + "verify_payment_proofs"],
            "match": ["sales:payment_proof"]},
    ]},
    {"section": "Catalog", "menu_code": "group-catalog", "items": [
        {"label": "Products", "icon": "fa-box-open", "url": "catalog:product_list",
         "perms": [P + "view_products"], "match": ["catalog:product", "catalog:variant", "catalog:barcode"]},
        {"label": "Categories", "icon": "fa-tags", "url": "catalog:category_list",
         "perms": [P + "view_products"], "match": ["catalog:category"]},
        {"label": "Subcategories", "icon": "fa-tag", "url": "catalog:subcategory_list",
         "perms": [P + "view_products"], "match": ["catalog:subcategory"]},
        {"label": "Brands", "icon": "fa-copyright", "url": "catalog:brand_list",
         "perms": [P + "view_products"], "match": ["catalog:brand"]},
        {"label": "Units", "icon": "fa-ruler-combined", "url": "catalog:unit_list",
         "perms": [P + "view_products"], "match": ["catalog:unit", "catalog:conversion"]},
    ]},
    {"section": "Inventory", "menu_code": "group-inventory", "items": [
        {"label": "Stock overview", "icon": "fa-boxes-stacked", "url": "inventory:overview",
         "perms": [P + "view_inventory"], "match": ["inventory:overview"]},
        {"label": "Stock movements", "icon": "fa-arrow-right-arrow-left", "url": "inventory:movement_list",
         "perms": [P + "view_inventory"], "match": ["inventory:movement"]},
        {"label": "Stock adjustments", "icon": "fa-sliders", "url": "inventory:adjust",
         "perms": [P + "manage_inventory"], "match": ["inventory:adjust"]},
        {"label": "Stock transfers", "icon": "fa-truck-ramp-box", "url": "inventory:transfer_list",
         "perms": [P + "manage_inventory"], "match": ["inventory:transfer"]},
        {"label": "Stock counts", "icon": "fa-clipboard-check", "url": "inventory:count_list",
         "perms": [P + "manage_inventory"], "match": ["inventory:count"]},
        {"label": "Expiration tracking", "icon": "fa-hourglass-half", "url": "inventory:expiry",
         "perms": [P + "view_inventory"], "match": ["inventory:expiry"]},
    ]},
    {"section": "Purchasing", "menu_code": "group-purchasing", "items": [
        {"label": "Suppliers", "icon": "fa-industry", "url": "suppliers:supplier_list",
         "perms": [P + "manage_suppliers"], "match": ["suppliers:"]},
        {"label": "Purchase orders", "icon": "fa-file-invoice", "url": "purchases:order_list",
         "perms": [P + "manage_purchases", P + "receive_stock"], "match": ["purchases:order", "purchases:payment"]},
        {"label": "Receiving", "icon": "fa-dolly", "url": "purchases:receipt_list",
         "perms": [P + "receive_stock"], "match": ["purchases:receipt"]},
        {"label": "Purchase returns", "icon": "fa-truck-arrow-right", "url": "purchases:return_list",
         "perms": [P + "manage_purchases"], "match": ["purchases:return"]},
    ]},
    {"section": "E-commerce", "menu_code": "group-commerce", "items": [
        {"label": "Online order requests", "icon": "fa-bag-shopping", "url": "commerce:queue",
         "perms": [], "match": ["commerce:queue", "commerce:detail", "commerce:review", "commerce:configure"]},
        {"label": "Online preparation queue", "icon": "fa-utensils", "url": "commerce:preparation",
         "perms": [], "match": ["commerce:preparation", "commerce:prepare"]},
        {"label": "Delivery management", "icon": "fa-truck", "url": "commerce:delivery",
         "perms": [], "match": ["commerce:delivery"]},
    ]},
    {"section": "Business", "menu_code": "group-business", "items": [
        {"label": "Mail and chat", "icon": "fa-envelope", "url": "core:communications",
         "perms": [], "match": ["core:communications", "core:messages"]},
        {"label": "Customers", "icon": "fa-address-book", "url": "customers:customer_list",
         "perms": [P + "manage_customers"], "match": ["customers:"]},
        {"label": "Promotions", "icon": "fa-tags", "url": "promotions:list",
         "perms": [P + "view_products"], "match": ["promotions:"]},  
        {"label": "Accounts payable", "icon": "fa-file-invoice-dollar", "url": "obligations:payables", "perms": [], "match": ["obligations:payables"]},
        {"label": "Accounts receivable", "icon": "fa-hand-holding-dollar", "url": "obligations:receivables", "perms": [], "match": ["obligations:receivables"]},
        {"label": "Funds & Treasury", "icon": "fa-landmark", "url": "treasury:index", "perms": [], "match": ["treasury:index"]},
        {"label": "Expense approvals & payments", "icon": "fa-file-invoice-dollar", "url": "treasury:expense_list", "perms": [], "match": ["treasury:expense"]},
        {"label": "Expense requests", "icon": "fa-file-invoice-dollar", "url": "expenses:request_list",
         "perms": [], "match": ["expenses:request"]},
        {"label": "Expenses", "icon": "fa-wallet", "url": "expenses:expense_list",
         "perms": [P + "manage_expenses"], "match": ["expenses:"]},
        {"label": "Reports", "icon": "fa-chart-line", "url": "reports:index",
         "perms": [P + "view_reports", P + "view_financial_reports"], "match": ["reports:"]},
    ]},
    {"section": "Administration", "menu_code": "group-administration", "items": [
        {"label": "Organization Management", "icon": "fa-sitemap", "url": "organization:index",
         "perms": [], "organization_admin": True, "match": ["organization:"]},
        {"label": "Business Users", "icon": "fa-users", "url": "accounts:business_user_list",
         "perms": [], "business_admin": True, "match": ["accounts:business_user", "accounts:personnel", "stores:business_administrator"]},
        {"label": "My Subscription", "icon": "fa-receipt", "url": "core:my_subscription",
         "perms": [], "primary_owner": True, "match": ["core:my_subscription", "core:compare_plans", "core:statement"]},
        {"label": "Module Management", "icon": "fa-cubes", "url": "core:modules",
         "perms": [], "platform_only": True, "match": ["core:module"]},
        {"label": "Subscriptions", "icon": "fa-layer-group", "url": "core:subscriptions",
         "perms": [], "platform_only": True, "match": ["core:subscription", "core:plan_changes", "core:decide_plan_change", "core:upgrade_statement", "core:statement"]},
        {"label": "Platform Users", "icon": "fa-users", "url": "accounts:user_list", "platform_only": True,
         "perms": [P + "view_users"], "match": ["accounts:user"]},
        {"label": "Platform Roles & permissions", "icon": "fa-user-shield", "url": "accounts:role_list", "platform_only": True,
         "perms": [P + "manage_users"], "match": ["accounts:role"]},
        {"label": "Platform Login history", "icon": "fa-clock-rotate-left", "url": "accounts:login_history", "platform_only": True,
         "perms": [P + "view_users"], "match": ["accounts:login_history"]},
        {"label": "Settings", "icon": "fa-gear", "url": "stores:settings",
         "perms": [P + "manage_settings"], "match": ["stores:settings", "stores:business_entity", "stores:store_", "stores:warehouse_", "stores:pos_terminal", "stores:printer_", "stores:regulatory_approval", "stores:registration_document"]},
        {"label": "Audit logs", "icon": "fa-clipboard-list", "url": "audit_logs:list",
         "perms": [P + "view_audit_logs"], "match": ["audit_logs:"]},
    ]},
]


def _allowed(user, item):
    if item["url"] == "core:communications":
        from .collaboration import businesses
        return user.is_authenticated and (user.is_superuser or businesses(user).exists())
    if item.get("url") == "stores:settings" and not user.has_perm(P + "manage_settings"):
        from apps.stores.setup_scope import owned_businesses
        return user.is_authenticated and owned_businesses(user).exists()
    if item.get("platform_only") and not (user.is_active and user.is_superuser):
        return False
    if item.get("primary_owner"):
        from apps.stores.setup_scope import owned_businesses
        return not user.is_superuser and owned_businesses(user).exists()
    if item.get("organization_admin"):
        from apps.organization.views import authorized_businesses
        return bool(authorized_businesses(user))
    if item.get("business_admin"):
        from apps.accounts.business_access import business_entities_for_user
        return user.is_active and (user.is_superuser or business_entities_for_user(user).exists())
    return not item["perms"] or any(user.has_perm(p) for p in item["perms"])


def _link(item, current):
    return {
        "type": "link", "label": item["label"], "icon": item["icon"], "href": reverse(item["url"]),
        "active": any(current.startswith(prefix) for prefix in item["match"]),
        "cta": item.get("cta", False),
    }


def build_navigation(user, current, *, capabilities=(), branch_links=(), workspace_branch=None,
                     operational_workspace=None):
    from apps.accounts.personnel_middleware import is_restricted_personnel
    from apps.accounts.operational_access import ROUTES
    from apps.accounts.personnel_middleware import ALLOWED_VIEWS

    restricted = is_restricted_personnel(user)

    from .inventory_overview_pilot import enabled as inventory_pilot_enabled, overview_visible

    from apps.catalog.secure_products import enabled as catalog_enabled, products_visible

    from . import store_inventory, store_sales, store_pos, store_purchasing

    from . import store_customers, store_expenses, store_promotions, store_treasury, store_obligations, store_commerce

    from . import catalog_config

    from . import store_reports

    def visible(item):
        from . import store_fulfillment
        if item["url"] == "commerce:preparation":
            return store_fulfillment.visible(user, operational_workspace, "preparation")
        if item["url"] == "commerce:delivery":
            return store_fulfillment.visible(user, operational_workspace, "delivery")
        if item["url"] in store_commerce.TOOLS:
            return store_commerce.visible(user, operational_workspace)
        if item["url"] in store_obligations.TOOLS:
            return store_obligations.visible(user, operational_workspace, item["url"])
        if item["url"] in store_treasury.TOOLS:
            return store_treasury.visible(user, operational_workspace, item["url"])
        if item["url"] == "reports:index" and store_reports.enabled():
            return store_reports.visible(user, operational_workspace)
        if item["url"] in catalog_config.TOOLS and catalog_config.enabled():
            return catalog_config.visible(user, operational_workspace, item["url"])
        if item["url"] in store_promotions.TOOLS and store_promotions.enabled():
            return store_promotions.visible(user, operational_workspace, item["url"])
        if item["url"] == "expenses:request_list" or (item["url"] in store_expenses.TOOLS and store_expenses.enabled()):
            return store_expenses.visible(user, operational_workspace, item["url"])
        if item["url"] in store_customers.TOOLS and store_customers.enabled():
            return store_customers.visible(user, operational_workspace)
        if item["url"].startswith(("purchases:", "suppliers:")) and store_purchasing.enabled():
            return item["url"] in store_purchasing.TOOLS and store_purchasing.visible(user, operational_workspace, item["url"])
        if item["url"] in {"sales:approvals", "sales:kitchen"} and not store_sales.enabled():
            return False
        if item["url"] in store_sales.TOOLS and store_sales.enabled():
            return store_sales.visible(user, operational_workspace, item["url"])
        if item["url"] in store_inventory.TOOLS and store_inventory.enabled():
            if item["url"] == "inventory:adjust":
                return any(store_inventory.adjustment_allowed(user, operational_workspace, code)
                           for code in ("direct", *store_inventory.ADJUSTMENT_ACTIONS))
            return store_inventory.visible(user, operational_workspace, item["url"])
        if catalog_enabled() and item["url"].startswith("catalog:"):
            return item["url"] == "catalog:product_list" and products_visible(user, operational_workspace)
        if item["url"] == "inventory:overview" and inventory_pilot_enabled():
            return overview_visible(user, operational_workspace)
        if not restricted:
            return _allowed(user, item)
        route = item["url"]
        if route in ROUTES:
            return ROUTES[route] in capabilities
        return route in ALLOWED_VIEWS and _allowed(user, item)

    from .page_pilot_policy import pilot_enabled_for
    pilot = pilot_enabled_for(user, "dashboard:index")
    nav = []
    for entry in NAVIGATION:
        if entry.get("url") == "sales:pos" and store_pos.enabled():
            if store_pos.visible(user, operational_workspace):
                nav.append(_link(entry, current))
            continue
        if pilot and entry.get("url") == "dashboard:index":
            from .page_navigation import build_page_navigation
            nav.extend(build_page_navigation(actor=user, branch=workspace_branch,
                                             current=current, reviewed_routes=("dashboard:index",)))
            continue
        if "section" in entry:
            items = entry["items"]
            if entry.get("menu_code") == "group-catalog" and catalog_config.enabled():
                items = [dict(i, match=["catalog:unit"]) if i["url"] == "catalog:unit_list" else i for i in items]
                items.append({"label": "Unit conversions", "url": "catalog:conversion_list",
                              "match": ["catalog:conversion"], "icon": "fa-right-left"})
            if entry.get("menu_code") == "group-purchasing" and store_purchasing.enabled():
                items = [dict(i, match=["purchases:order"]) if i["url"] == "purchases:order_list" else i
                         for i in items]
                items.append({"label": "Supplier payments", "url": "purchases:payment_create",
                              "match": ["purchases:payment"], "icon": "fa-wallet"})
            if entry.get("menu_code") == "group-business" and store_promotions.enabled():
                items = [dict(i, match=["promotions:list", "promotions:detail", "promotions:create", "promotions:edit"])
                         if i["url"] == "promotions:list" else i for i in items]
                items.append({"label": "Promotion reports", "url": "promotions:report",
                              "match": ["promotions:report"], "icon": "fa-chart-line"})
            if entry.get("menu_code") == "group-business" and store_expenses.enabled():
                items = [dict(i, label="Expense records", match=["expenses:expense"]) if i["url"] == "expenses:expense_list" else i
                         for i in items]
                items.append({"label": "Expense categories", "url": "expenses:category_list",
                              "match": ["expenses:category"], "icon": "fa-tags"})
            links = [_link(i, current) for i in items if visible(i)]
            if links:
                nav.append({"type": "section", "label": entry["section"]})
                nav.extend(links)
        elif (entry["url"] == "sales:pos" and "use_pos" in capabilities
              or entry["url"] == "dashboard:index" and "view_dashboard" in capabilities
              or visible(entry)):
            nav.append(_link(entry, current))
    from .module_navigation import arrange
    return arrange(nav + list(branch_links))
