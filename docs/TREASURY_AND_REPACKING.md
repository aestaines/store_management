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
active shift. The operator who requests an expense cannot approve that request.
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
Request, independently review, then pay. A successful payment writes the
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
