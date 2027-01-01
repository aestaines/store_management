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

### Example — minimart stock bought on credit

For a test supplier, create an order for ₱10,000, receive the goods into the
selected branch, and leave the purchase unpaid. Open Accounting > Accounts
payable: Received is ₱10,000, Paid is ₱0, and Balance is ₱10,000 (assuming no
returns or credits). Set the agreed due date. Once an actual ₱4,000 payment is
verified, record it using Pay from treasury, with the appropriate active
funding account, method and payment reference. The order balance becomes
₱6,000 and that account's balance decreases by ₱4,000. Record the remaining
₱6,000 only when actually paid; the order then appears under Settled. Check
payment History and the linked Treasury debit(s). Existing recorded payments
are already included: never record the same payment twice.

The current payable register is purchase-order-based, not a general bill
register. Utility bills, rent and other operating expenses use Expenses >
Expense requests and Treasury approval/payment. Approved but unpaid utility
requests do not create accounts payable rows automatically. Supplier payments
settle inventory purchase obligations without creating an additional operating
expense. Dedicated non-purchase bill payables and their integration with
expense requests are not yet implemented.

## Receivables
- Register verified external unpaid invoices or opening customer balances with
  the original document reference, issue date, due date and verification notes.
  This does not issue a sales invoice, post revenue, or change stock.
- Record verified collections, including partial payments, into an active
  branch treasury account. The transaction records one linked treasury credit.
- Aging buckets are current, 1–30, 31–60, 61–90, and 91+ days overdue; the
  outstanding summary is branch-wide, and the list can be filtered by status.
- Invoice-level AP installment schedules, advances, credit
  notes/write-offs, corrections/reversals and general ledger posting are later
  milestones. Do not use negative amounts or external funding as workarounds.

## POS customer credit pilot (opt in)

Use only in local development until acceptance testing. Set
`ERP_POS_CREDIT_ENABLED=true` with the existing POS and obligations flags enabled,
then migrate, synchronize operational capabilities and run `prepare_store_pos --apply`.
Ensure Financial obligations and Customers are entitled and the Receivables page
is prepared. The primary owner or authorized personnel with POS page access,
checkout, select_customer and credit_sale actions can record credit.

Select a registered customer, add a new cart, enable Sell on customer credit
and confirm the agreed due date. The full server-computed total is linked to a
single receivable in the same transaction that issues the sale and consumes stock.
No Payment row, drawer-open ticket or treasury funds are created at checkout.
The receipt identifies the original credit amount and date; the terminal readings
reconcile gross sales as actual payments plus credit at checkout. Subsequent
verified partial/full collections use Accounts receivable and credit the selected
funding account without adding revenue or cash to the original POS shift.

Initial restrictions: full credit only (no downpayment/split credit), no held
or kiosk carts, no loyalty points on credit sales, no POS returns/refunds on
linked credit sales until a coordinated adjustment and credit-note workflow is
available. Do not register a duplicate external invoice for a linked sale.
