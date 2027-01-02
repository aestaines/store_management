"""Trusted action contracts.

Registration describes a supported operation.
It does not grant access or activate runtime enforcement.
"""

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class ActionContract:
    module: str
    resource: str
    action: str
    label: str

    @property
    def key(self):
        return f"{self.module}.{self.resource}.{self.action}"


INVENTORY = "aes.retail.inventory"

INVENTORY_ACTIONS = (
    ActionContract(INVENTORY, "stock", "view", "View stock"),
    ActionContract(INVENTORY, "stock", "view_cost", "View stock valuation"),
    ActionContract(INVENTORY, "stock", "export", "Export stock overview"),
    ActionContract(INVENTORY, "movements", "export", "Export stock movements"),
    ActionContract(INVENTORY, "stock", "adjust", "Adjust stock directly without approval"),
    ActionContract(INVENTORY, "adjustments", "request", "Draft, submit and cancel own stock adjustments"),
    ActionContract(INVENTORY, "adjustments", "approve", "Approve or reject branch stock adjustments"),
    ActionContract(INVENTORY, "adjustments", "view", "View branch adjustment history"),
    ActionContract(INVENTORY, "movements", "view", "View stock movements"),
    ActionContract(INVENTORY, "transfers", "view", "View stock transfers"),
    ActionContract(INVENTORY, "transfers", "create", "Create stock transfer"),
    ActionContract(INVENTORY, "transfers", "request", "Request stock for the selected branch"),
    ActionContract(INVENTORY, "transfers", "approve", "Approve or reject requests and confirm reported shortages"),
    ActionContract(INVENTORY, "transfers", "dispatch", "Dispatch approved transfers"),
    ActionContract(INVENTORY, "transfers", "receive", "Receive transfers and report shortages"),
    ActionContract(INVENTORY, "counts", "view", "View stock counts"),
    ActionContract(INVENTORY, "counts", "create", "Create stock count"),
    ActionContract(INVENTORY, "counts", "update", "Save and submit counted quantities"),
    ActionContract(INVENTORY, "counts", "apply", "Review, return or approve stock counts"),
    ActionContract(INVENTORY, "counts", "cancel", "Cancel stock count"),
    ActionContract(INVENTORY, "expiry", "view", "View expiration tracking"),
    ActionContract(INVENTORY, "expiry", "export", "Export expiration records"),
)


def build_action_index(contracts):
    index = {}

    for contract in contracts:
        if not all((
            contract.module,
            contract.resource,
            contract.action,
            contract.label,
        )):
            raise ValueError("Incomplete action contract.")

        if contract.key in index:
            raise ValueError(
                f"Duplicate action contract: {contract.key}"
            )

        index[contract.key] = contract

    return MappingProxyType(index)


CATALOG = "aes.retail.catalog"

CONFIG_ACTIONS = (
    ActionContract(CATALOG, "categories", "view", "View categories"),
    ActionContract(CATALOG, "categories", "create", "Add categories"),
    ActionContract(CATALOG, "categories", "update", "Edit categories"),
    ActionContract(CATALOG, "categories", "status", "Activate or deactivate categories"),
    ActionContract(CATALOG, "categories", "delete", "Delete categories"),
    ActionContract(CATALOG, "subcategories", "view", "View subcategories"),
    ActionContract(CATALOG, "subcategories", "create", "Add subcategories"),
    ActionContract(CATALOG, "subcategories", "update", "Edit subcategories"),
    ActionContract(CATALOG, "subcategories", "status", "Activate or deactivate subcategories"),
    ActionContract(CATALOG, "subcategories", "delete", "Delete subcategories"),
    ActionContract(CATALOG, "brands", "view", "View brands"),
    ActionContract(CATALOG, "brands", "create", "Add brands"),
    ActionContract(CATALOG, "brands", "update", "Edit brands"),
    ActionContract(CATALOG, "brands", "status", "Activate or deactivate brands"),
    ActionContract(CATALOG, "brands", "delete", "Delete brands"),
    ActionContract(CATALOG, "units", "view", "View units"),
    ActionContract(CATALOG, "units", "create", "Add units"),
    ActionContract(CATALOG, "units", "update", "Edit units"),
    ActionContract(CATALOG, "units", "status", "Activate or deactivate units"),
    ActionContract(CATALOG, "units", "delete", "Delete units"),
    ActionContract(CATALOG, "conversions", "view", "View unit conversions"),
    ActionContract(CATALOG, "conversions", "create", "Add unit conversions"),
    ActionContract(CATALOG, "conversions", "update", "Edit unit conversions"),
    ActionContract(CATALOG, "conversions", "delete", "Delete unit conversions"),
)

CATALOG_ACTIONS = CONFIG_ACTIONS + (
    ActionContract(CATALOG, "products", "view", "View products"),
    ActionContract(CATALOG, "products", "create", "Create products"),
    ActionContract(CATALOG, "products", "update", "Update products"),
    ActionContract(CATALOG, "products", "activate", "Activate products"),
    ActionContract(CATALOG, "products", "deactivate", "Deactivate products"),
    ActionContract(CATALOG, "products", "bulk_activate", "Bulk activate products"),
    ActionContract(CATALOG, "products", "bulk_deactivate", "Bulk deactivate products"),
    ActionContract(CATALOG, "products", "import", "Import products"),
    ActionContract(CATALOG, "products", "export", "Export products"),
    ActionContract(CATALOG, "products", "print", "Print product listing"),
    ActionContract(CATALOG, "products", "download_template", "Download import template"),
    ActionContract(CATALOG, "products", "view_cost", "View cost price"),
    ActionContract(CATALOG, "products", "update_cost", "Update cost price"),
    ActionContract(CATALOG, "variants", "create", "Create product variants"),
    ActionContract(CATALOG, "variants", "update", "Update product variants"),
    ActionContract(CATALOG, "variants", "activate", "Activate product variants"),
    ActionContract(CATALOG, "variants", "deactivate", "Deactivate product variants"),
    ActionContract(CATALOG, "barcodes", "create", "Create barcodes"),
    ActionContract(CATALOG, "barcodes", "delete", "Delete barcodes"),
    ActionContract(CATALOG, "product_conversions", "create", "Create product conversions"),
    ActionContract(CATALOG, "product_conversions", "delete", "Delete product conversions"),
    ActionContract(CATALOG, "cleanup", "view", "View product cleanup"),
    ActionContract(CATALOG, "cleanup", "execute", "Execute product cleanup"),
    ActionContract(CATALOG, "weighing", "print", "Use weighing station and print package labels"),
    ActionContract(CATALOG, "labels", "print", "Print barcode labels"),
)

SALES = "aes.retail.sales"
HELD_ACTIONS = (
    ActionContract(SALES, "held", "hold", "Hold own POS cart and reserve stock"),
    ActionContract(SALES, "held", "resume", "Resume own held sales at POS"),
    ActionContract(SALES, "held", "discard", "Discard own held sales and release stock"),
)
SALES_ACTIONS = HELD_ACTIONS + (
    ActionContract(SALES, "kitchen", "view", "View the branch kitchen queue"),
    ActionContract(SALES, "kitchen", "prepare", "Check off prepared items"),
    ActionContract(SALES, "kitchen", "claim", "Release completed orders for pickup"),
    ActionContract(SALES, "transactions", "view", "View own transactions"),
    ActionContract(SALES, "transactions", "view_branch", "Include other cashiers’ transactions"),
    ActionContract(SALES, "transactions", "receipt_view", "View own receipts"),
    ActionContract(SALES, "transactions", "receipt_branch", "Include other cashiers’ receipts (requires branch transactions and receipt access)"),
    ActionContract(SALES, "transactions", "reprint", "Reprint receipts"),
    ActionContract(SALES, "transactions", "invoice_pdf", "Download invoice copies as PDF"),
    ActionContract(SALES, "transactions", "print_history", "View receipt print and download history"),
    ActionContract(SALES, "held", "view", "View own held sales"),
    ActionContract(SALES, "held", "view_branch", "Include other cashiers’ held sales"),
    ActionContract(SALES, "returns", "view", "View your returns and requests"),
    ActionContract(SALES, "returns", "request", "Request returns on accessible transactions"),
    ActionContract(SALES, "returns", "approve", "Approve or reject another user's branch return requests"),
    ActionContract(SALES, "returns", "view_branch", "Include returns processed by others"),
    ActionContract(SALES, "payment_proofs", "view", "View your payment proof statuses"),
    ActionContract(SALES, "payment_proofs", "view_branch", "Include other uploaders at this branch"),
    ActionContract(SALES, "payment_proofs", "view_image", "View private proof images and payment references"),
    ActionContract(SALES, "payment_proofs", "approve", "Verify another cashier’s payment proof"),
    ActionContract(SALES, "payment_proofs", "reject", "Reject another cashier’s proof with a reason"),
    ActionContract(SALES, "regulatory", "view", "View branch approvals and evidence references"),
    ActionContract(SALES, "regulatory", "prepare", "Prepare branch and terminal approvals"),
    ActionContract(SALES, "regulatory", "verify", "Verify another preparer's approval"),
    ActionContract(SALES, "regulatory", "reject", "Reject another preparer's approval"),
    ActionContract(SALES, "regulatory", "draft_series", "Draft branch invoice ranges for owner review"),
    ActionContract(SALES, "invoice_series", "view", "View invoice series (owner only)"),
)

POS = "aes.retail.pos"
POS_ACTIONS = (
    ActionContract(POS, "terminal", "view", "Open and reserve a POS terminal"),
    ActionContract(POS, "terminal", "checkout", "Charge sales and print own receipts"),
    ActionContract(POS, "terminal", "select_customer", "Search and attach business customers"),
    ActionContract(POS, "terminal", "discount", "Apply manual discounts"),
    ActionContract(POS, "terminal", "wholesale", "Use wholesale prices"),
    ActionContract(POS, "terminal", "shift_open", "Open cashier shift"),
    ActionContract(POS, "terminal", "cash_in", "Record cash in"),
    ActionContract(POS, "terminal", "cash_out", "Record cash out"),
    ActionContract(POS, "terminal", "shift_read", "View X-reading and shift history"),
    ActionContract(POS, "terminal", "cash_refund", "Pay approved cash refunds from own shift"),
    ActionContract(POS, "terminal", "shift_close", "Count cash and close own shift"),
    ActionContract(POS, "terminal", "receive_cash", "Receive cash collections"),
    ActionContract(POS, "terminal", "collect_cash", "Collect retained cash and request mid-shift collections"),
    ActionContract(POS, "terminal", "branch_history", "View all shifts and drawer events in the selected branch"),
    ActionContract(POS, "terminal", "handover_cash", "Hand cash to a collector during a shift"),
    ActionContract(POS, "terminal", "credit_sale", "Record a sale on agreed customer credit"),
)

SUPPLIERS = "aes.retail.suppliers"
PURCHASES = "aes.retail.purchases"
PURCHASING_ACTIONS = (
    ActionContract(SUPPLIERS, "directory", "catalogue", "View supplier products and costs"),
    ActionContract(SUPPLIERS, "directory", "link", "Assign supplier products"),
    ActionContract(SUPPLIERS, "directory", "unlink", "Remove supplier product links"),
    ActionContract(PURCHASES, "orders", "print", "Print purchase orders"),
    ActionContract(PURCHASES, "orders", "revise", "Reopen unreceived orders for revision"),
    ActionContract(PURCHASES, "payments", "view", "View branch order balances and payment history"),
    ActionContract(PURCHASES, "payments", "record", "Record supplier payments"),
    ActionContract(PURCHASES, "returns", "view", "View purchase returns and credits"),
    ActionContract(PURCHASES, "returns", "create", "Return received goods and credit the order (requires Purchase orders view)"),
    ActionContract(SUPPLIERS, "directory", "view", "View business suppliers"),
    ActionContract(SUPPLIERS, "directory", "create", "Add suppliers"),
    ActionContract(SUPPLIERS, "directory", "update", "Edit supplier details"),
    ActionContract(SUPPLIERS, "directory", "status", "Activate or deactivate suppliers"),
    ActionContract(PURCHASES, "orders", "view", "View branch orders and purchase costs"),
    ActionContract(PURCHASES, "orders", "create", "Create drafts"),
    ActionContract(PURCHASES, "orders", "update", "Edit draft orders"),
    ActionContract(PURCHASES, "orders", "submit", "Submit for approval"),
    ActionContract(PURCHASES, "orders", "cancel", "Cancel open orders"),
    ActionContract(PURCHASES, "approvals", "approve", "Approve another buyer’s order (requires Purchase orders view)"),
    ActionContract(PURCHASES, "receipts", "view", "View branch goods receipts"),
    ActionContract(PURCHASES, "receipts", "receive", "Receive approved orders into stock (requires Purchase orders view)"),
)

CUSTOMERS = "aes.retail.customers"
CUSTOMER_ACTIONS = (
    ActionContract(CUSTOMERS, "directory", "view", "View business customers"),
    ActionContract(CUSTOMERS, "directory", "create", "Add customer contacts"),
    ActionContract(CUSTOMERS, "directory", "update", "Edit customer contacts"),
    ActionContract(CUSTOMERS, "directory", "discount", "Set standing discounts"),
    ActionContract(CUSTOMERS, "directory", "eligibility", "Manage statutory and BNPC verification"),
    ActionContract(CUSTOMERS, "directory", "status", "Activate or deactivate customers"),
)

EXPENSES = "aes.retail.expenses"
EXPENSE_ACTIONS = (
    ActionContract(EXPENSES, "records", "view", "View branch expenses"),
    ActionContract(EXPENSES, "records", "create", "Add expenses or submit expense requests"),
    ActionContract(EXPENSES, "records", "view_requests_branch", "View all expense requests in the selected branch"),
    ActionContract(EXPENSES, "records", "update", "Edit branch expenses"),
    ActionContract(EXPENSES, "records", "delete", "Delete expenses"),
    ActionContract(EXPENSES, "records", "receipt", "View expense receipts"),
    ActionContract(EXPENSES, "categories", "view", "View expense categories"),
    ActionContract(EXPENSES, "categories", "create", "Add expense categories"),
    ActionContract(EXPENSES, "categories", "update", "Edit expense categories and status"),
)

PROMOTIONS = "aes.retail.promotions"
PROMOTION_ACTIONS = (
    ActionContract(PROMOTIONS, "offers", "view", "View promotions"),
    ActionContract(PROMOTIONS, "offers", "create", "Create inactive promotions"),
    ActionContract(PROMOTIONS, "offers", "update", "Edit promotion details and coverage"),
    ActionContract(PROMOTIONS, "offers", "status", "Activate or deactivate promotions"),
    ActionContract(PROMOTIONS, "offers", "delete", "Delete unused promotions"),
    ActionContract(PROMOTIONS, "performance", "view", "View promotion reports"),
    ActionContract(PROMOTIONS, "performance", "export", "Export promotion reports"),
)

REPORTS = "aes.retail.reports"
SALES_REPORTS = (
    ("sales-summary", "sales summary"),
    ("sales-by-product", "sales by product"),
    ("sales-by-category", "sales by category"),
    ("sales-by-cashier", "sales by cashier"),
    ("sales-by-payment", "sales by payment method"),
)
INVENTORY_REPORTS = (
    ("stock-current", "current stock"),
    ("low-stock", "low-stock products"),
    ("out-of-stock", "out-of-stock products"),
    ("inventory-valuation", "inventory valuation at cost"),
    ("stock-movements", "stock movements"),
    ("expiring", "expiring products"),
    ("damaged", "damaged and expired goods"),
)
PURCHASE_REPORTS = (
    ("purchase-history", "purchase history"),
    ("supplier-purchases", "purchases by supplier"),
    ("supplier-balances", "outstanding supplier balances"),
)
FINANCIAL_REPORTS = (
    ("expense-summary", "Expense summary"),
    ("expenses-by-category", "Expenses by category"),
    ("profit-and-loss", "Profit and loss"),
)
REVIEWED_REPORTS = SALES_REPORTS + INVENTORY_REPORTS + PURCHASE_REPORTS + FINANCIAL_REPORTS
REPORT_ACTIONS = tuple(
    ActionContract(REPORTS, slug.replace("-", "_"), action, f"{action.title()} {label}")
    for slug, label in REVIEWED_REPORTS for action in ("view", "export")
)

TREASURY = "aes.platform.treasury"
TREASURY_ACTIONS = tuple(
    ActionContract(TREASURY, resource, action, label)
    for resource, action, label in (
        ("funds", "view", "View branch funding accounts and ledger"),
        ("funds", "create", "Create and deactivate funding accounts"),
        ("funds", "fund", "Record verified external funding"),
        ("funds", "transfer", "Transfer between branch funding accounts"),
        ("funds", "reconcile", "Compare actual balances against the ledger"),
        ("funds", "import", "Import verified POS collections or deposits"),
        ("expenses", "view", "View expense requests"),
        ("expenses", "request", "Submit expense requests"),
        ("expenses", "approve", "Approve or reject expense requests (primary owner exception)"),
        ("expenses", "pay", "Record approved expense payments from treasury"),
        ("expenses", "pay_drawer", "Pay approved expenses from own active POS drawer"),
    )
)


OBLIGATIONS = "aes.platform.obligations"
OBLIGATION_ACTIONS = tuple(
    ActionContract(OBLIGATIONS, resource, action, label)
    for resource, action, label in (
        ("payables", "view", "View supplier obligations"),
        ("payables", "set_due", "Set supplier payment due date"),
        ("payables", "settle", "Pay supplier from treasury"),
        ("receivables", "view", "View customer obligations"),
        ("receivables", "register", "Register verified customer credit"),
        ("receivables", "collect", "Record customer collection into treasury"),
    )
)

COMMERCE = "aes.commerce.orders"
COMMERCE_ACTIONS = (
    ActionContract(COMMERCE, "requests", "view", "View branch online order requests"),
    ActionContract(COMMERCE, "requests", "review", "Review, confirm, reject and update online order status"),
    ActionContract(COMMERCE, "requests", "configure", "Enable online order requests and fulfillment options"),
)

DELIVERY = "aes.commerce.delivery"
PREPARATION_ACTIONS = (
    ActionContract(COMMERCE, "preparation", "view", "View branch online preparation queue"),
    ActionContract(COMMERCE, "preparation", "prepare", "Start and finish online order preparation"),
)
DELIVERY_ACTIONS = (
    ActionContract(DELIVERY, "deliveries", "view", "View assigned deliveries"),
    ActionContract(DELIVERY, "deliveries", "manage", "Assign drivers and dispatch branch deliveries"),
    ActionContract(DELIVERY, "deliveries", "deliver", "Confirm delivery handover"),
)

ACTION_CONTRACTS = PREPARATION_ACTIONS + DELIVERY_ACTIONS + COMMERCE_ACTIONS + OBLIGATION_ACTIONS + TREASURY_ACTIONS + REPORT_ACTIONS + PROMOTION_ACTIONS + EXPENSE_ACTIONS + CUSTOMER_ACTIONS + INVENTORY_ACTIONS + CATALOG_ACTIONS + SALES_ACTIONS + POS_ACTIONS + PURCHASING_ACTIONS

BY_KEY = build_action_index(ACTION_CONTRACTS)


def action_for(module, resource, action):
    """Return an exact contract, or None for unknown actions."""
    if not all(isinstance(value, str) for value in (module, resource, action)):
        return None

    contract = BY_KEY.get(f"{module}.{resource}.{action}")

    if contract is None:
        return None

    if (contract.module, contract.resource, contract.action) != (
        module, resource, action
    ):
        return None

    return contract
