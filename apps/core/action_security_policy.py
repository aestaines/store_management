"""Administrator action security classification.

Classification is not a grant or runtime activation.
Unknown and unreviewed actions are denied by default.
"""

from enum import Enum

from .action_registry import COMMERCE, PREPARATION_ACTIONS, DELIVERY_ACTIONS, BY_KEY, CONFIG_ACTIONS, EXPENSE_ACTIONS, TREASURY_ACTIONS, OBLIGATION_ACTIONS, PROMOTION_ACTIONS, REPORT_ACTIONS, INVENTORY, CATALOG, SALES, POS, PURCHASES, SUPPLIERS, CUSTOMERS


class ActionSecurity(str, Enum):
    OPERATIONAL = "operational"
    SENSITIVE = "sensitive"
    OWNER_CONTROLLED = "owner_controlled"
    REVIEW_REQUIRED = "review_required"


_OPERATIONAL = frozenset({
    *(contract.key for contract in PREPARATION_ACTIONS),
    f"{SALES}.transactions.view",
    f"{SALES}.held.view",
    f"{SALES}.kitchen.view",
    f"{SALES}.kitchen.prepare",
    f"{INVENTORY}.stock.view",
    f"{INVENTORY}.movements.view",
    f"{INVENTORY}.transfers.view",
    f"{INVENTORY}.counts.view",
    f"{INVENTORY}.counts.create",
    f"{INVENTORY}.counts.update",
    f"{INVENTORY}.expiry.view",

    f"{CATALOG}.products.view",
    f"{CATALOG}.products.create",
    f"{CATALOG}.products.update",
    f"{CATALOG}.products.print",
    f"{CATALOG}.products.download_template",
    f"{CATALOG}.variants.create",
    f"{CATALOG}.variants.update",
    f"{CATALOG}.barcodes.create",
    f"{CATALOG}.labels.print",
    f"{CATALOG}.weighing.print",
})


_SENSITIVE = frozenset({
    *(contract.key for contract in DELIVERY_ACTIONS),
    f"{COMMERCE}.requests.view",
    f"{COMMERCE}.requests.review",
    *(f"{SALES}.regulatory.{name}" for name in ("view", "prepare", "verify", "reject", "draft_series")),
    *(contract.key for contract in REPORT_ACTIONS),
    *(contract.key for contract in PROMOTION_ACTIONS),
    *(contract.key for contract in EXPENSE_ACTIONS),
    *(contract.key for contract in TREASURY_ACTIONS),
    *(contract.key for contract in OBLIGATION_ACTIONS),
    *(contract.key for contract in CONFIG_ACTIONS),
    f"{CUSTOMERS}.directory.view",
    f"{CUSTOMERS}.directory.create",
    f"{CUSTOMERS}.directory.update",
    f"{CUSTOMERS}.directory.discount",
    f"{CUSTOMERS}.directory.eligibility",
    f"{CUSTOMERS}.directory.status",
    f"{SUPPLIERS}.directory.catalogue",
    f"{SUPPLIERS}.directory.link",
    f"{SUPPLIERS}.directory.unlink",
    f"{PURCHASES}.orders.print",
    f"{PURCHASES}.orders.revise",
    f"{PURCHASES}.payments.view",
    f"{PURCHASES}.payments.record",
    f"{PURCHASES}.returns.view",
    f"{PURCHASES}.returns.create",
    f"{SUPPLIERS}.directory.view",
    f"{SUPPLIERS}.directory.create",
    f"{SUPPLIERS}.directory.update",
    f"{SUPPLIERS}.directory.status",
    f"{PURCHASES}.orders.view",
    f"{PURCHASES}.orders.create",
    f"{PURCHASES}.orders.update",
    f"{PURCHASES}.orders.submit",
    f"{PURCHASES}.orders.cancel",
    f"{PURCHASES}.approvals.approve",
    f"{PURCHASES}.receipts.view",
    f"{PURCHASES}.receipts.receive",
    f"{POS}.terminal.view",
    f"{POS}.terminal.checkout",
    f"{POS}.terminal.select_customer",
    f"{POS}.terminal.discount",
    f"{POS}.terminal.wholesale",
    f"{POS}.terminal.shift_open",
    f"{POS}.terminal.cash_in",
    f"{POS}.terminal.cash_out",
    f"{POS}.terminal.shift_read",
    f"{POS}.terminal.cash_refund",
    f"{POS}.terminal.shift_close",
    f"{POS}.terminal.receive_cash",
    f"{POS}.terminal.collect_cash",
    f"{POS}.terminal.branch_history",
    f"{POS}.terminal.handover_cash",
    f"{POS}.terminal.credit_sale",
    f"{SALES}.transactions.view_branch",
    f"{SALES}.transactions.receipt_view",
    f"{SALES}.transactions.receipt_branch",
    f"{SALES}.transactions.reprint",
    f"{SALES}.transactions.invoice_pdf",
    f"{SALES}.transactions.print_history",
    f"{SALES}.held.view_branch",
    f"{SALES}.kitchen.claim",
    f"{SALES}.held.hold",
    f"{SALES}.held.resume",
    f"{SALES}.held.discard",
    f"{SALES}.returns.view",
    f"{SALES}.returns.request",
    f"{SALES}.returns.approve",
    f"{SALES}.returns.view_branch",
    f"{SALES}.payment_proofs.view",
    f"{SALES}.payment_proofs.view_image",
    f"{SALES}.payment_proofs.approve",
    f"{SALES}.payment_proofs.reject",
    f"{SALES}.payment_proofs.view_branch",
    f"{INVENTORY}.stock.view_cost",
    f"{INVENTORY}.stock.export",
    f"{INVENTORY}.movements.export",
    f"{INVENTORY}.stock.adjust",
    f"{INVENTORY}.adjustments.request",
    f"{INVENTORY}.adjustments.approve",
    f"{INVENTORY}.adjustments.view",
    f"{INVENTORY}.transfers.create",
    f"{INVENTORY}.transfers.request",
    f"{INVENTORY}.transfers.approve",
    f"{INVENTORY}.transfers.dispatch",
    f"{INVENTORY}.transfers.receive",
    f"{INVENTORY}.counts.apply",
    f"{INVENTORY}.counts.cancel",
    f"{INVENTORY}.expiry.export",

    f"{CATALOG}.products.activate",
    f"{CATALOG}.products.deactivate",
    f"{CATALOG}.products.bulk_activate",
    f"{CATALOG}.products.bulk_deactivate",
    f"{CATALOG}.products.import",
    f"{CATALOG}.products.export",
    f"{CATALOG}.products.view_cost",
    f"{CATALOG}.products.update_cost",
    f"{CATALOG}.variants.activate",
    f"{CATALOG}.variants.deactivate",
    f"{CATALOG}.barcodes.delete",
    f"{CATALOG}.product_conversions.create",
    f"{CATALOG}.product_conversions.delete",
})


_OWNER_CONTROLLED = frozenset({
    f"{COMMERCE}.requests.configure",
    f"{SALES}.invoice_series.view",
    f"{CATALOG}.cleanup.view",
    f"{CATALOG}.cleanup.execute",
})


# Expand only after explicit security and scope review.
DELEGABLE_ACTIONS = frozenset()


def security_classification(action_key):
    if not isinstance(action_key, str):
        return ActionSecurity.REVIEW_REQUIRED

    if action_key not in BY_KEY:
        return ActionSecurity.REVIEW_REQUIRED

    if action_key in _OWNER_CONTROLLED:
        return ActionSecurity.OWNER_CONTROLLED

    if action_key in _OPERATIONAL:
        return ActionSecurity.OPERATIONAL

    if action_key in _SENSITIVE:
        return ActionSecurity.SENSITIVE

    return ActionSecurity.REVIEW_REQUIRED


def is_delegable_action(action_key):
    classification = security_classification(action_key)

    return (
        classification in (
            ActionSecurity.OPERATIONAL,
            ActionSecurity.SENSITIVE,
        )
        and action_key in DELEGABLE_ACTIONS
    )
