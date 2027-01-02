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
    ("expense-summary", "Expense summary"),
    ("expenses-by-category", "Expenses by category"),
    ("profit-and-loss", "Profit and loss"),
)

PAGES = (
    Page("organization.structure", "aes.platform.organization", "Organization structure", (
        "organization:index",
        "organization:overview",
    )),
    Page("organization.appointments", "aes.platform.organization", "Personnel assignments", (
        "organization:bulk_position",
        "organization:position_personnel",
        "organization:supervisor_options",
        "organization:reporting",
        "organization:personnel",
        "organization:appointment",
    )),
    Page("administration.personnel", "aes.platform.personnel", "Personnel", (
        "accounts:personnel_create",
        "accounts:personnel_photo",
        "accounts:personnel_branches",
        "accounts:personnel_edit",
        "accounts:personnel_list",
        "accounts:personnel_lifecycle",
        "accounts:personnel_invitation",
        "accounts:personnel_bulk_invitations",
        "accounts:personnel_import",
        "accounts:personnel_import_template",
        "accounts:personnel_import_history",
        "accounts:personnel_import_rejected",
    )),
    Page("administration.business_users", "aes.platform.personnel", "Business users", (
        "accounts:business_user_list",
    )),
    Page("settings.branches", "aes.platform.settings", "Branches", (
        "stores:store_create",
        "stores:store_edit",
    )),
    Page("settings.warehouses", "aes.platform.settings", "Warehouses", (
        "stores:warehouse_create",
        "stores:warehouse_edit",
        "stores:warehouse_toggle",
    )),
    Page("settings.terminals", "aes.platform.settings", "POS terminals", (
        "stores:pos_terminal_create",
        "stores:pos_terminal_edit",
    )),
    Page("settings.printers", "aes.platform.settings", "Printers", (
        "stores:printer_create", "stores:printer_edit",
    )),
    Page("settings.regulatory", "aes.platform.settings", "Regulatory approvals", (
        "stores:api_regulatory_approval_terminal_options",
        "stores:regulatory_approval_list",
        "stores:regulatory_approval_create",
        "stores:regulatory_approval_edit",
        "stores:regulatory_approval_action",
    )),
    Page("business.collaboration", "aes.platform.collaboration", "Mail and chat", (
        "core:communications",
        "core:messages",
        "core:chat_file",
    )),
    Page("administration.audit", "aes.platform.audit", "Audit logs", (
        "audit_logs:list",
        "audit_logs:detail",
    )),
    Page("pos.checkout", "aes.retail.pos", "POS Terminal", (
        "sales:pos",
        "sales:api_terminal_options",
        "sales:api_terminal_acquire",
        "sales:api_terminal_heartbeat",
        "sales:api_terminal_release",
        "sales:api_lookup",
        "sales:api_search",
        "sales:api_preview",
        "sales:api_payment_proof_upload",
        "sales:api_checkout",
        "sales:api_hold",
    )),
    Page("sales.kitchen", "aes.retail.sales", "Kitchen queue", (
        "sales:kitchen", "sales:kitchen_prepare", "sales:kitchen_claim",
    )),
    Page("sales.held", "aes.retail.sales", "Held sales", (
        "sales:hold_list",
        "sales:hold_resume",
        "sales:hold_discard",
    )),
    Page("sales.transactions", "aes.retail.sales", "Transactions", (
        "sales:sale_list",
        "sales:sale_detail",
        "sales:receipt_copy",
        "sales:receipt_reprint",
        "sales:invoice_pdf",
    )),
    Page("sales.returns", "aes.retail.sales", "Sales returns", (
        "sales:return_list",
        "sales:return_start",
        "sales:return_detail",
        "sales:return_create",
    )),
    Page("sales.payment_verification", "aes.retail.sales", "Payment verification", (
        "sales:payment_proof_list",
        "sales:payment_proof_image",
        "sales:payment_proof_approve",
        "sales:payment_proof_reject",
        "sales:payment_proof_detail",
    )),
    Page("sales.regulatory", "aes.retail.sales", "Regulatory approvals", (
        "sales:approvals", "sales:approval_new", "sales:approval_edit", "sales:approval_action", "sales:approval_series",
    )),
    Page("settings.invoice_series", "aes.retail.sales", "Invoice series", (
        "sales:api_invoice_series_terminal_options",
        "sales:invoice_series_list",
        "sales:invoice_series_create",
        "sales:invoice_series_detail",
        "sales:invoice_series_edit",
        "sales:invoice_series_action",
        "sales:invoice_series_replacement",
    )),
    Page("purchases.orders", "aes.retail.purchases", "Purchase orders", (
        "purchases:order_list",
        "purchases:order_create",
        "purchases:order_detail",
        "purchases:order_edit",
        "purchases:order_print",
        "purchases:order_submit",
        "purchases:order_draft",
        "purchases:order_cancel",
    )),
    Page("purchases.approvals", "aes.retail.purchases", "Purchase approvals", (
        "purchases:order_approve",
    )),
    Page("purchases.receiving", "aes.retail.purchases", "Receiving", (
        "purchases:order_receive",
        "purchases:receipt_list",
        "purchases:receipt_detail",
    )),
    Page("purchases.payments", "aes.retail.purchases", "Purchase payments", (
        "purchases:payment_create",
    )),
    Page("purchases.returns", "aes.retail.purchases", "Purchase returns", (
        "purchases:return_list",
        "purchases:return_create",
        "purchases:return_detail",
    )),
    Page("purchasing.suppliers", "aes.retail.suppliers", "Suppliers", (
        "suppliers:supplier_list",
        "suppliers:supplier_create",
        "suppliers:supplier_detail",
        "suppliers:supplier_edit",
        "suppliers:supplier_toggle",
        "suppliers:supplier_product_add",
        "suppliers:supplier_product_delete",
    )),
    Page("business.customers", "aes.retail.customers", "Customers", (
        "customers:customer_list",
        "customers:customer_create",
        "customers:customer_detail",
        "customers:customer_edit",
        "customers:customer_toggle",
    )),
    Page("business.promotions", "aes.retail.promotions", "Promotions", (
        "promotions:list",
        "promotions:create",
        "promotions:detail",
        "promotions:edit",
        "promotions:delete",
        "promotions:toggle_status",
    )),
    Page("reports.promotions", "aes.retail.promotions", "Promotion reports", (
        "promotions:report",
        "promotions:report_csv",
        "promotions:report_excel",
        "promotions:report_pdf",
    )),
    Page("commerce.preparation", "aes.commerce.orders", "Online preparation queue", (
        "commerce:preparation", "commerce:prepare",
    )),
    Page("commerce.delivery", "aes.commerce.delivery", "Delivery management", (
        "commerce:delivery", "commerce:delivery_manage", "commerce:delivery_handover",
    )),
    Page("commerce.requests", "aes.commerce.orders", "Online order requests", (
        "commerce:queue", "commerce:detail", "commerce:review", "commerce:configure",
    )),
    Page("obligations.payables", "aes.platform.obligations", "Accounts payable", (
        "obligations:payables", "obligations:set_due", "obligations:settle",
    )),
    Page("obligations.receivables", "aes.platform.obligations", "Accounts receivable", (
        "obligations:receivables", "obligations:register", "obligations:collect",
    )),
    Page("treasury.funds", "aes.platform.treasury", "Funds & Treasury", (
        "treasury:index", "treasury:account_create", "treasury:account_deactivate",
        "treasury:fund", "treasury:transfer", "treasury:reconcile",
        "treasury:import_collection", "treasury:import_deposit",
    )),
    Page("treasury.expenses", "aes.platform.treasury", "Expense approvals & payments", (
        "treasury:expense_list", "treasury:expense_request", "treasury:expense_review", "treasury:expense_pay",
    )),
    Page("business.expenses", "aes.retail.expenses", "Expenses", (
        "expenses:expense_list",
        "expenses:expense_create",
        "expenses:request_list",
        "expenses:request_submit",
        "expenses:expense_edit",
        "expenses:expense_delete",
        "expenses:expense_receipt",
    )),
    Page("settings.expense_categories", "aes.retail.expenses", "Expense categories", (
        "expenses:category_list",
        "expenses:category_create",
        "expenses:category_edit",
    )),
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
        "catalog:weighing",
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
        "catalog:brand_toggle",
        "catalog:brand_list",
        "catalog:brand_create",
        "catalog:brand_edit",
        "catalog:brand_delete",
    )),
    Page("settings.catalog.units", "aes.retail.catalog", "Units", (
        "catalog:unit_toggle",
        "catalog:unit_list",
        "catalog:unit_create",
        "catalog:unit_edit",
        "catalog:unit_delete",
    )),
    Page("settings.catalog.conversions", "aes.retail.catalog", "Unit conversions", (
        "catalog:conversion_remove",
        "catalog:conversion_edit",
        "catalog:conversion_list",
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
