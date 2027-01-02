"""Trusted route-to-action mappings.

Metadata only. Registration does not grant permissions
or replace existing runtime authorization.
"""

from types import MappingProxyType

from .action_registry import DELIVERY, COMMERCE, CATALOG, INVENTORY, SALES, PURCHASES, SUPPLIERS, CUSTOMERS, EXPENSES, PROMOTIONS, TREASURY, OBLIGATIONS, action_for


def build_route_index(entries):
    index = {}

    for route, methods, module, resource, action in entries:
        contract = action_for(module, resource, action)

        if contract is None:
            raise ValueError(
                f"Unknown action contract: {module}.{resource}.{action}"
            )

        for method in methods:
            if method not in {"GET", "HEAD", "POST"}:
                raise ValueError(f"Unsupported HTTP method: {method}")

            key = (route, method)

            if key in index:
                raise ValueError(f"Duplicate route mapping: {key}")

            index[key] = contract

    return MappingProxyType(index)


READ = ("GET", "HEAD")
FORM = ("GET", "HEAD", "POST")
POST = ("POST",)


INVENTORY_ROUTES = (
    ("inventory:overview", READ, INVENTORY, "stock", "view"),
    ("inventory:adjust", FORM, INVENTORY, "stock", "adjust"),
    ("inventory:movement_list", READ, INVENTORY, "movements", "view"),
    ("inventory:transfer_list", READ, INVENTORY, "transfers", "view"),
    ("inventory:transfer_detail", READ, INVENTORY, "transfers", "view"),
    ("inventory:transfer_create", FORM, INVENTORY, "transfers", "create"),
    ("inventory:count_list", READ, INVENTORY, "counts", "view"),
    ("inventory:count_detail", READ, INVENTORY, "counts", "view"),
    ("inventory:count_create", FORM, INVENTORY, "counts", "create"),
    ("inventory:expiry", READ, INVENTORY, "expiry", "view"),
    ("inventory:expiry_export", READ, INVENTORY, "expiry", "export"),
)


CONFIG_ROUTES = (
    ("catalog:category_list", READ, CATALOG, "categories", "view"),
    ("catalog:category_create", FORM, CATALOG, "categories", "create"),
    ("catalog:category_edit", FORM, CATALOG, "categories", "update"),
    ("catalog:category_toggle", POST, CATALOG, "categories", "status"),
    ("catalog:category_delete", POST, CATALOG, "categories", "delete"),
    ("catalog:subcategory_list", READ, CATALOG, "subcategories", "view"),
    ("catalog:subcategory_create", FORM, CATALOG, "subcategories", "create"),
    ("catalog:subcategory_edit", FORM, CATALOG, "subcategories", "update"),
    ("catalog:subcategory_toggle", POST, CATALOG, "subcategories", "status"),
    ("catalog:subcategory_delete", POST, CATALOG, "subcategories", "delete"),
    ("catalog:brand_list", READ, CATALOG, "brands", "view"),
    ("catalog:brand_create", FORM, CATALOG, "brands", "create"),
    ("catalog:brand_edit", FORM, CATALOG, "brands", "update"),
    ("catalog:brand_toggle", POST, CATALOG, "brands", "status"),
    ("catalog:brand_delete", POST, CATALOG, "brands", "delete"),
    ("catalog:unit_list", READ, CATALOG, "units", "view"),
    ("catalog:unit_create", FORM, CATALOG, "units", "create"),
    ("catalog:unit_edit", FORM, CATALOG, "units", "update"),
    ("catalog:unit_toggle", POST, CATALOG, "units", "status"),
    ("catalog:unit_delete", POST, CATALOG, "units", "delete"),
    ("catalog:conversion_list", READ, CATALOG, "conversions", "view"),
    ("catalog:conversion_create", FORM, CATALOG, "conversions", "create"),
    ("catalog:conversion_edit", FORM, CATALOG, "conversions", "update"),
    ("catalog:conversion_remove", POST, CATALOG, "conversions", "delete"),
)

CATALOG_ROUTES = CONFIG_ROUTES + (
    ("catalog:product_list", READ, CATALOG, "products", "view"),
    ("catalog:product_detail", READ, CATALOG, "products", "view"),
    ("catalog:product_create", FORM, CATALOG, "products", "create"),
    ("catalog:product_edit", FORM, CATALOG, "products", "update"),
    ("catalog:product_import", FORM, CATALOG, "products", "import"),
    ("catalog:product_import_template", READ, CATALOG, "products", "download_template"),
    ("catalog:product_export", READ, CATALOG, "products", "export"),
    ("catalog:product_export_pdf", READ, CATALOG, "products", "print"),
    ("catalog:product_cleanup", READ, CATALOG, "cleanup", "view"),
    ("catalog:product_cleanup_confirm", POST, CATALOG, "cleanup", "view"),
    ("catalog:product_cleanup_execute", POST, CATALOG, "cleanup", "execute"),
    ("catalog:variant_create", FORM, CATALOG, "variants", "create"),
    ("catalog:variant_edit", FORM, CATALOG, "variants", "update"),
    ("catalog:barcode_create", FORM, CATALOG, "barcodes", "create"),
    ("catalog:barcode_delete", POST, CATALOG, "barcodes", "delete"),
    ("catalog:product_conversion_create", FORM, CATALOG, "product_conversions", "create"),
    ("catalog:weighing", ("GET", "HEAD", "POST"), CATALOG, "weighing", "print"),
    ("catalog:variant_label", READ, CATALOG, "labels", "print"),
)


SALES_ROUTES = (
    ("sales:approvals", READ, SALES, "regulatory", "view"),
    ("sales:approval_new", FORM, SALES, "regulatory", "prepare"),
    ("sales:approval_edit", FORM, SALES, "regulatory", "prepare"),
    ("sales:approval_series", FORM, SALES, "regulatory", "draft_series"),
    ("sales:sale_list", READ, SALES, "transactions", "view"),
    ("sales:sale_detail", READ, SALES, "transactions", "view"),
    ("sales:receipt_copy", READ, SALES, "transactions", "receipt_view"),
    ("sales:receipt_reprint", POST, SALES, "transactions", "reprint"),
    ("sales:invoice_pdf", POST, SALES, "transactions", "invoice_pdf"),
    ("sales:kitchen", READ, SALES, "kitchen", "view"),
    ("sales:kitchen_prepare", POST, SALES, "kitchen", "prepare"),
    ("sales:kitchen_claim", POST, SALES, "kitchen", "claim"),
    ("sales:hold_list", READ, SALES, "held", "view"),
    ("sales:return_list", READ, SALES, "returns", "view"),
    ("sales:return_start", READ, SALES, "returns", "view"),
    ("sales:return_start", POST, SALES, "returns", "approve"),
    ("sales:return_create", FORM, SALES, "returns", "request"),
    ("sales:return_detail", READ, SALES, "returns", "view"),
    ("sales:payment_proof_list", READ, SALES, "payment_proofs", "view"),
    ("sales:payment_proof_detail", READ, SALES, "payment_proofs", "view_image"),
    ("sales:payment_proof_image", READ, SALES, "payment_proofs", "view_image"),
    ("sales:payment_proof_approve", POST, SALES, "payment_proofs", "approve"),
    ("sales:payment_proof_reject", POST, SALES, "payment_proofs", "reject"),
    ("sales:invoice_series_list", READ, SALES, "invoice_series", "view"),
)

CUSTOMER_ROUTES = (
    ("customers:customer_list", READ, CUSTOMERS, "directory", "view"),
    ("customers:customer_detail", READ, CUSTOMERS, "directory", "view"),
    ("customers:customer_create", FORM, CUSTOMERS, "directory", "create"),
    ("customers:customer_edit", FORM, CUSTOMERS, "directory", "update"),
    ("customers:customer_toggle", POST, CUSTOMERS, "directory", "status"),
)

PURCHASING_ROUTES = (
    ("suppliers:supplier_product_add", READ, SUPPLIERS, "directory", "catalogue"),
    ("suppliers:supplier_product_add", POST, SUPPLIERS, "directory", "link"),
    ("suppliers:supplier_product_delete", POST, SUPPLIERS, "directory", "unlink"),
    ("purchases:order_print", READ, PURCHASES, "orders", "print"),
    ("purchases:order_draft", POST, PURCHASES, "orders", "revise"),
    ("purchases:payment_create", READ, PURCHASES, "payments", "view"),
    ("purchases:payment_create", POST, PURCHASES, "payments", "record"),
    ("purchases:return_list", READ, PURCHASES, "returns", "view"),
    ("purchases:return_detail", READ, PURCHASES, "returns", "view"),
    ("purchases:return_create", FORM, PURCHASES, "returns", "create"),
    ("suppliers:supplier_list", READ, SUPPLIERS, "directory", "view"),
    ("suppliers:supplier_detail", READ, SUPPLIERS, "directory", "view"),
    ("suppliers:supplier_create", FORM, SUPPLIERS, "directory", "create"),
    ("suppliers:supplier_edit", FORM, SUPPLIERS, "directory", "update"),
    ("suppliers:supplier_toggle", POST, SUPPLIERS, "directory", "status"),
    ("purchases:order_list", READ, PURCHASES, "orders", "view"),
    ("purchases:order_detail", READ, PURCHASES, "orders", "view"),
    ("purchases:order_create", FORM, PURCHASES, "orders", "create"),
    ("purchases:order_edit", FORM, PURCHASES, "orders", "update"),
    ("purchases:order_submit", POST, PURCHASES, "orders", "submit"),
    ("purchases:order_approve", POST, PURCHASES, "approvals", "approve"),
    ("purchases:order_cancel", POST, PURCHASES, "orders", "cancel"),
    ("purchases:order_receive", FORM, PURCHASES, "receipts", "receive"),
    ("purchases:receipt_list", READ, PURCHASES, "receipts", "view"),
    ("purchases:receipt_detail", READ, PURCHASES, "receipts", "view"),
)

EXPENSE_ROUTES = (
    ("expenses:expense_list", READ, EXPENSES, "records", "view"),
    ("expenses:expense_create", FORM, EXPENSES, "records", "create"),
    ("expenses:request_list", READ, EXPENSES, "records", "view"),
    ("expenses:request_submit", POST, EXPENSES, "records", "create"),
    ("expenses:expense_edit", FORM, EXPENSES, "records", "update"),
    ("expenses:expense_delete", POST, EXPENSES, "records", "delete"),
    ("expenses:expense_receipt", READ, EXPENSES, "records", "receipt"),
    ("expenses:category_list", READ, EXPENSES, "categories", "view"),
    ("expenses:category_create", FORM, EXPENSES, "categories", "create"),
    ("expenses:category_edit", FORM, EXPENSES, "categories", "update"),
)

PROMOTION_ROUTES = (
    ("promotions:list", READ, PROMOTIONS, "offers", "view"),
    ("promotions:detail", READ, PROMOTIONS, "offers", "view"),
    ("promotions:create", FORM, PROMOTIONS, "offers", "create"),
    ("promotions:edit", FORM, PROMOTIONS, "offers", "update"),
    ("promotions:toggle_status", POST, PROMOTIONS, "offers", "status"),
    ("promotions:delete", POST, PROMOTIONS, "offers", "delete"),
    ("promotions:report", READ, PROMOTIONS, "performance", "view"),
    ("promotions:report_csv", READ, PROMOTIONS, "performance", "export"),
    ("promotions:report_excel", READ, PROMOTIONS, "performance", "export"),
    ("promotions:report_pdf", READ, PROMOTIONS, "performance", "export"),
)


TREASURY_ROUTES = (
    ("treasury:index", READ, TREASURY, "funds", "view"),
    ("treasury:account_create", POST, TREASURY, "funds", "create"),
    ("treasury:account_deactivate", POST, TREASURY, "funds", "create"),
    ("treasury:fund", POST, TREASURY, "funds", "fund"),
    ("treasury:transfer", POST, TREASURY, "funds", "transfer"),
    ("treasury:reconcile", POST, TREASURY, "funds", "reconcile"),
    ("treasury:import_collection", POST, TREASURY, "funds", "import"),
    ("treasury:import_deposit", POST, TREASURY, "funds", "import"),
    ("treasury:expense_list", READ, TREASURY, "expenses", "view"),
    ("treasury:expense_request", POST, TREASURY, "expenses", "request"),
    ("treasury:expense_review", POST, TREASURY, "expenses", "approve"),
    ("treasury:expense_pay", POST, TREASURY, "expenses", "pay"),
)

OBLIGATION_ROUTES = (
    ("obligations:payables", READ, OBLIGATIONS, "payables", "view"),
    ("obligations:set_due", POST, OBLIGATIONS, "payables", "set_due"),
    ("obligations:settle", POST, OBLIGATIONS, "payables", "settle"),
    ("obligations:receivables", READ, OBLIGATIONS, "receivables", "view"),
    ("obligations:register", POST, OBLIGATIONS, "receivables", "register"),
    ("obligations:collect", POST, OBLIGATIONS, "receivables", "collect"),
)

FULFILLMENT_ROUTES = (
    ("commerce:preparation", READ, COMMERCE, "preparation", "view"),
    ("commerce:prepare", POST, COMMERCE, "preparation", "prepare"),
    ("commerce:delivery", READ, DELIVERY, "deliveries", "view"),
    ("commerce:delivery_manage", POST, DELIVERY, "deliveries", "manage"),
    ("commerce:delivery_handover", POST, DELIVERY, "deliveries", "deliver"),
)
COMMERCE_ROUTES = (
    ("commerce:queue", READ, COMMERCE, "requests", "view"),
    ("commerce:detail", READ, COMMERCE, "requests", "view"),
    ("commerce:review", POST, COMMERCE, "requests", "review"),
    ("commerce:configure", POST, COMMERCE, "requests", "configure"),
)

ROUTE_ACTIONS = build_route_index(
    INVENTORY_ROUTES + CATALOG_ROUTES + SALES_ROUTES + PURCHASING_ROUTES + CUSTOMER_ROUTES + EXPENSE_ROUTES + PROMOTION_ROUTES + TREASURY_ROUTES + OBLIGATION_ROUTES + COMMERCE_ROUTES + FULFILLMENT_ROUTES
)


def action_for_route(route_name, method):
    """Return an exact static mapping or None.

    None is not an authorization decision.
    Dynamic and unregistered routes require separate handling.
    """
    if not isinstance(route_name, str) or not isinstance(method, str):
        return None

    return ROUTE_ACTIONS.get((route_name, method))
