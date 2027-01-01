# Treasury, expense funding and multi-size packaging

## Safe local setup (development)
This batch is additive. Migrate the database and keep production disabled until
the new permissions and workflows have been verified. For local MySQL/MariaDB
development enable the existing business workspace and the treasury flag:

    ERP_BUSINESS_WORKSPACE_ENABLED=true
    ERP_TREASURY_ENABLED=true

With a local development database and DEBUG enabled:

    python manage.py migrate
    python manage.py sync_module_registry --menus --apply
    python manage.py sync_page_registry --apply
    python manage.py sync_operational_capabilities --apply
    python manage.py prepare_treasury
    python manage.py prepare_treasury --apply

Add **Funds & Treasury** (aes.platform.treasury) to the target subscription plan.
Ensure the branch and expense categories are configured. Accounting is the
shared launcher grouping, not a complete accounting system.

Give page access and the corresponding actions to only authorized personnel:
view funds, create/deactivate accounts, record external funding, transfer,
reconcile, import verified POS cash; view/request/approve/pay expenses; pay from
POS drawer. Drawer payment also needs the existing POS cash-out permission and
active shift. Personnel and delegated administrators need an independent reviewer. The currently designated primary business owner may approve their own request, with an immutable owner-self-approved marker and audit event.
No setup command gives business users grants or creates balances.

## Funding
A branch can have multiple funding accounts: cash safe, petty cash, bank,
wallet. Verify opening cash once; label capital, loans and other non-POS
external receipts accurately. Record physical funds before posting the ledger.
Same-branch transfers create a linked credit/debit and no revenue or expense.
A reconciliation records the expected and actual amounts and explanation, not a
balance adjustment. Existing POS collections and matched bank deposits can be
imported once; a collection imported to cash cannot also be recorded in the
old deposit register. Move such cash from safe to bank using a treasury
transfer with the deposit reference.

## Expenses
Request, review, then pay. Only the primary owner can self-approve; other users require an independent reviewer. A successful payment writes the
linked funding entry or POS cash-out event and an expense in a single
transaction. An insufficient balance, rejected request or already-paid request
cannot post a second expense. Reports continue to read the Expense table.
Legacy expense records are labeled Unlinked; existing records are not
retroactively debited. When treasury is enabled and entitled, use requests
rather than direct expense creation. Posted funded expenses cannot be edited
or deleted through the expense screens.

## Multiple package sizes
In Catalog / Weighing station, select Repack, the weighed variant and source
lot (or scan an available shelf-package barcode). Enter up to eight different
gross/tare/count/cost rows, at most 200 packages total. The operation reserves
the combined net weight, generates a unique label per package, and preserves
physical stock, original lot and expiry. Repacking a shelf label invalidates
the old barcode, limits output to original net weight, and makes any remaining
amount loose stock. The whole run rolls back on failure. Packaging cost is
entered per package; no automatic expense or payment is created.

## Scope boundaries
This does not connect to banks/wallets, establish a full general ledger, perform
cross-branch funding transfers, or pay suppliers/payroll automatically. It does
not yet manufacture separate fixed-unit SKUs from a bulk SKU; existing unit
conversions and same-variant weighed packages remain supported. Historical
expenses are not backfilled. Reversals and controlled balance corrections
should be designed before live deployment. Validate local flows and CI on
develop prior to a release to master.


## Treasury workspace navigation
Open **Funds & Treasury** for the selected branch. The Overview is read-only
and summarizes verified funds, accounts and the five latest ledger entries.
Use the tabs to work in one area at a time:

- **Accounts:** create or deactivate empty accounts and see balances.
- **Funding:** record verified external funding, opening balances, capital or loans.
- **Transfers:** move funds between active accounts within the branch.
- **Collections & deposits:** import eligible verified POS cash and reconciled bank deposits.
- **Reconciliation:** compare actual balances to the ledger and review previous comparisons.
- **Transactions:** filter posted movements by transaction type or search for a reference,
  account name or remarks.
- **Expense requests:** submit, approve and pay expense requests using existing permissions.

Only authorized tabs appear; expense access remains independent of funds access.
Successful and rejected treasury write attempts return to their operation tab.
This navigation change needs no new database migration or registry synchronization.


### Single-owner utility bill example

Create an active Electricity, Water or Internet category for the business.
In Funds & Treasury > Accounts create the real bank, cash safe, petty cash or
wallet account, then record verified opening funds or import verified collections.
In Expense requests submit the bill (category, provider, amount, description),
approve it and open Pay from treasury. The account selector shows current balances
and only accounts with sufficient available funds; the service recalculates the
balance at posting. Approval never posts an expense or reduces a balance.
Attach the actual payment receipt and reference if available (reference required).
The paid record appears in Expenses and in the Treasury transaction history.
An approved request may instead be paid from the authorized POS drawer if the
review explicitly permits it. Funding is never fabricated or silently deducted
from sales. Historical legacy expenses are not backfilled automatically.

### Operational expense requests and financial control

When the Expenses and Treasury workspace flags are enabled and both modules are
entitled, Expenses → Expense requests is the personnel entry point. The existing
Expenses page grant and records.view action allow monitoring one's own requests;
records.create permits submission. No Treasury page or action grant is needed to
submit, and the operational history does not render funding account names,
balances, approval controls or disbursement forms. Grant the optional
records.view_requests_branch action explicitly for cross-requester monitoring
within the selected branch; it does not grant approval or payment authority.

Finance personnel still use Funds & Treasury → Expense approvals & payments.
Review and payment continue using the original Treasury capabilities and the
same ExpenseRequest records, including the primary-owner-only self-approval
policy. Treasury-only roles/installations retain the existing submission form
for compatibility. Direct legacy expense creation remains blocked when the
controlled workflow applies. Once paid, the existing expense register and
Treasury ledger receive the linked records atomically.

For an existing local development database with an active Expenses page, first
register the two explicitly reviewed new route selectors. The generic page sync
intentionally rejects expansion of a page that already has live grants.

    python manage.py register_expense_request_routes
    python manage.py register_expense_request_routes --apply

This command checks existing base selectors, module ownership and the exact
read/create action contracts; it leaves all page and action grants and activation
unchanged. Fresh databases use normal page synchronization instead.

Then synchronize page routes, actions and menus, and prepare the Expenses definitions:

    python manage.py sync_module_registry --menus --apply
    python manage.py sync_page_registry --apply
    python manage.py sync_operational_capabilities --apply
    python manage.py prepare_store_expenses --apply

No new schema migration or automatic personnel grant is required. Existing
Expenses records.view and records.create grants continue to apply. Review the
optional branch monitoring permission separately.

### Expense register payment status

The Expense records table shows a green **Paid** badge for expenses linked to
a paid request (including POS drawer payouts) and a neutral **Recorded only**
badge for direct/manual or historical expenses without a linked payment.
Recorded only does not assert that a bill is unpaid. The status filter combines
with the existing branch, category, search and date filters; the displayed total
reflects the filtered records. Pending, approved but unpaid and rejected
requests remain in Expense requests. No balances or legacy records are changed.
