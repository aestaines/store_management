"""Explicit page-to-action bindings.

Metadata only. Bindings do not grant access, activate pages,
or replace object-level and workflow authorization.
"""

from types import MappingProxyType

from .action_registry import (
    BY_KEY as ACTIONS,
    CATALOG,
    INVENTORY,
    SALES,
    POS,
    DELIVERY, COMMERCE, PURCHASES, SUPPLIERS, CUSTOMERS, EXPENSES, PROMOTIONS, REPORTS, REVIEWED_REPORTS, TREASURY, OBLIGATIONS,
)

from .page_registry import BY_KEY as PAGES


PAGE_ACTION_BINDINGS = (
    ("commerce.preparation", COMMERCE, "preparation", ("view", "prepare")),
    ("commerce.delivery", DELIVERY, "deliveries", ("view", "manage", "deliver")),
    ("commerce.requests", COMMERCE, "requests", ("view", "review", "configure")),
    ("obligations.payables", OBLIGATIONS, "payables", ("view", "set_due", "settle")),
    ("obligations.receivables", OBLIGATIONS, "receivables", ("view", "register", "collect")),
    ("treasury.funds", TREASURY, "funds", ("view", "create", "fund", "transfer", "reconcile", "import")),
    ("treasury.expenses", TREASURY, "expenses", ("view", "request", "approve", "pay", "pay_drawer")),
    *(("reports." + slug, REPORTS, slug.replace("-", "_"), ("view", "export"))
      for slug, _ in REVIEWED_REPORTS),
    ("business.promotions", PROMOTIONS, "offers", ("view", "create", "update", "status", "delete")),
    ("reports.promotions", PROMOTIONS, "performance", ("view", "export")),
    ("business.expenses", EXPENSES, "records", ("view", "create", "view_requests_branch", "update", "delete", "receipt")),
    ("settings.expense_categories", EXPENSES, "categories", ("view", "create", "update")),
    ("settings.catalog.categories", CATALOG, "categories", ("view", "create", "update", "status", "delete")),
    ("settings.catalog.subcategories", CATALOG, "subcategories", ("view", "create", "update", "status", "delete")),
    ("settings.catalog.brands", CATALOG, "brands", ("view", "create", "update", "status", "delete")),
    ("settings.catalog.units", CATALOG, "units", ("view", "create", "update", "status", "delete")),
    ("settings.catalog.conversions", CATALOG, "conversions", ("view", "create", "update", "delete")),
    ("business.customers", CUSTOMERS, "directory", ("view", "create", "update", "discount", "eligibility", "status")),
    ("purchasing.suppliers", SUPPLIERS, "directory", ("view", "create", "update", "status", "catalogue", "link", "unlink",)),
    ("purchases.orders", PURCHASES, "orders", ("view", "create", "update", "submit", "cancel", "print", "revise",)),
    ("purchases.payments", PURCHASES, "payments", ("view", "record")),
    ("purchases.returns", PURCHASES, "returns", ("view", "create")),
    ("purchases.approvals", PURCHASES, "approvals", ("approve",)),
    ("purchases.receiving", PURCHASES, "receipts", ("view", "receive",)),
    ("pos.checkout", POS, "terminal", ("view", "checkout", "select_customer", "discount", "wholesale", "shift_open", "cash_in", "cash_out", "shift_read", "cash_refund", "shift_close", "receive_cash", "collect_cash", "branch_history", "handover_cash", "credit_sale")),
    ("sales.transactions", SALES, "transactions", ("view", "view_branch", "receipt_view", "receipt_branch", "reprint", "invoice_pdf", "print_history")),
    ("sales.kitchen", SALES, "kitchen", ("view", "prepare", "claim")),
    ("sales.held", SALES, "held", ("view", "view_branch", "hold", "resume", "discard")),
    ("sales.returns", SALES, "returns", ("view", "view_branch", "request", "approve")),
    ("sales.payment_verification", SALES, "payment_proofs", ("view", "view_branch", "view_image", "approve", "reject")),
    ("sales.regulatory", SALES, "regulatory", ("view", "prepare", "verify", "reject", "draft_series")),
    ("settings.invoice_series", SALES, "invoice_series", ("view",)),
    (
        "inventory.overview",
        INVENTORY,
        "stock",
        ("view", "view_cost", "export"),
    ),
    ("inventory.adjustments", INVENTORY, "adjustments", ("request", "approve", "view")),
    (
        "inventory.adjustments",
        INVENTORY,
        "stock",
        ("adjust",),
    ),
    (
        "inventory.movements",
        INVENTORY,
        "movements",
        ("view", "export"),
    ),
    (
        "inventory.transfers",
        INVENTORY,
        "transfers",
        ("view", "create", "request", "approve", "dispatch", "receive"),
    ),
    (
        "inventory.counts",
        INVENTORY,
        "counts",
        ("view", "create", "update", "apply", "cancel"),
    ),
    (
        "inventory.expiry",
        INVENTORY,
        "expiry",
        ("view", "export"),
    ),
    (
        "catalog.products",
        CATALOG,
        "products",
        (
            "view",
            "create",
            "update",
            "activate",
            "deactivate",
            "bulk_activate",
            "bulk_deactivate",
            "import",
            "export",
            "print",
            "download_template",
            "view_cost",
            "update_cost",
        ),
    ),
    (
        "catalog.products",
        CATALOG,
        "variants",
        ("create", "update", "activate", "deactivate"),
    ),
    (
        "catalog.products",
        CATALOG,
        "barcodes",
        ("create", "delete"),
    ),
    (
        "catalog.products",
        CATALOG,
        "product_conversions",
        ("create", "delete"),
    ),
    (
        "catalog.products",
        CATALOG,
        "labels",
        ("print",),
    ),
    (
        "catalog.products",
        CATALOG,
        "weighing",
        ("print",),
    ),
    (
        "catalog.product_cleanup",
        CATALOG,
        "cleanup",
        ("view", "execute"),
    ),
)


def build_page_action_indexes(bindings):
    by_page = {}
    by_action = {}

    for page_key, module, resource, actions in bindings:
        page = PAGES.get(page_key)

        if page is None:
            raise ValueError(
                f"Unknown page: {page_key}"
            )

        if page.module != module:
            raise ValueError(
                f"Page module mismatch: {page_key}"
            )

        if not actions:
            raise ValueError(
                f"Empty action binding: {page_key}"
            )

        for action in actions:
            key = f"{module}.{resource}.{action}"

            contract = ACTIONS.get(key)

            if contract is None:
                raise ValueError(
                    f"Unknown action: {key}"
                )

            if (
                contract.module,
                contract.resource,
                contract.action,
            ) != (module, resource, action):
                raise ValueError(
                    f"Invalid action identity: {key}"
                )

            if key in by_action:
                raise ValueError(
                    f"Duplicate action binding: {key}"
                )

            by_page.setdefault(page_key, set()).add(key)
            by_action[key] = page_key

    return (
        MappingProxyType({
            page: frozenset(keys)
            for page, keys in by_page.items()
        }),
        MappingProxyType(by_action),
    )


ACTIONS_BY_PAGE, PAGE_BY_ACTION = build_page_action_indexes(
    PAGE_ACTION_BINDINGS
)


def actions_for_page(page_key):
    if not isinstance(page_key, str):
        return frozenset()

    return ACTIONS_BY_PAGE.get(
        page_key,
        frozenset(),
    )


def page_for_action(action_key):
    if not isinstance(action_key, str):
        return None

    return PAGE_BY_ACTION.get(action_key)


def is_page_action_bound(page_key, action_key):
    if not isinstance(page_key, str):
        return False

    if not isinstance(action_key, str):
        return False

    return action_key in actions_for_page(page_key)
