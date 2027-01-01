# Financial obligations — retail pilot

Accounts payable and accounts receivable form a separate subscription module,
`aes.platform.obligations`, under Accounting. This pilot requires Treasury,
Purchases (including its dependencies) and Customers. Both tabs use the selected
branch; treasury settlement is a verified record of an actual payment/receipt,
not a payment gateway. Existing balances and purchase records are not migrated or
reposted. No automatic debt is inferred from paid POS sales.

## Local setup
Enable ERP_BUSINESS_WORKSPACE_ENABLED, ERP_TREASURY_ENABLED and
ERP_OBLIGATIONS_ENABLED in the local development environment. With DEBUG enabled
and MySQL/MariaDB:

    python manage.py migrate
    python manage.py sync_module_registry --menus --apply
    python manage.py sync_page_registry --apply
    python manage.py sync_operational_capabilities --apply
    python manage.py prepare_obligations
    python manage.py prepare_obligations --apply

Include Financial obligations and its dependencies in a test subscription plan.
Activate only after review. Give authorized personnel both the relevant page and
action grants (payables view/set_due/settle, receivables view/register/collect).
A view grant alone cannot post settlements. The current primary owner policy
applies; delegated administrators retain the existing review policy.

## Payables
- Only received/partially received orders are included. The original receipt
  totals, supplier credits and payment records determine the order balance.
- Set the agreed *order-level* due date; do not infer it from expected delivery.
  Unscheduled balances are displayed separately. Supplier-wide unallocated
  credits can restrict what the existing purchasing service permits paying.
- Record a new verified payment from a branch treasury account. The same atomic
  transaction creates the original PurchasePayment and a linked treasury debit.
  A retry of the identical key returns the original settlement; overpayment or
  insufficient funds rolls back both records.
- Historical or separately recorded purchase payments already reduce the order
  balance and appear as not linked to treasury. Do not pay or import them again.

## Receivables
- Register verified external unpaid invoices or opening customer balances with
  the original document reference, issue date, due date and verification notes.
  This does not issue a sales invoice, post revenue, or change stock.
- Record verified collections, including partial payments, into an active
  branch treasury account. The transaction records one linked treasury credit.
- Aging buckets are current, 1–30, 31–60, 61–90, and 91+ days overdue; the
  outstanding summary is branch-wide, and the list can be filtered by status.
- POS credit checkout, invoice-level AP installment schedules, advances, credit
  notes/write-offs, corrections/reversals and general ledger posting are later
  milestones. Do not use negative amounts or external funding as workarounds.
