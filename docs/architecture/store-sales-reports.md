# Store Management sales, inventory, purchasing and financial reports

Enable ERP_BUSINESS_WORKSPACE_ENABLED and ERP_STORE_REPORTS_ENABLED in local development.
With the reports flag enabled the Reports directory lists only authorized sales, inventory, purchasing and financial reports. Other legacy report slugs are blocked during this pilot. Promotion performance remains under Promotions.

1. Include Reports in the business plan. Run `python manage.py sync_page_registry` and `python manage.py sync_operational_capabilities`. Check the previews before applying missing definitions with `--apply`.
2. Run `python manage.py prepare_store_reports`, review the 18 pages and 36 actions, then repeat with `--apply`. This assigns no grants.
3. In position permissions select the relevant report and View. Grant Export separately to allow CSV and Excel. The directory appears automatically with the first authorized report.
4. Select the business and branch in the cashier session. Check Store Management → Reports. Remove Export and retry the saved download link. Remove View and confirm the report vanishes. Repeat with another branch and an excluded plan.

Sales summary uses transaction dates for billed totals and refund dates for payouts. Product and category reports default to **By refund date** in Store Management. Their Net after returns column reconciles to revenue excluding tax in Profit and loss. Refunds of earlier sales can produce negative rows. Choose **Against original sales** to include all returns against the selected sales, including later refunds. Legacy reports retain the original sale basis. Download filenames include the selected basis. Payment totals use applied amounts, excluding change. Cashier totals are billed sales before refunds. These reports do not calculate profit or close a register.

## Inventory reports

Enable ERP_STORE_INVENTORY_ENABLED and ERP_INVENTORY_OVERVIEW_PILOT_ENABLED with Reports and Inventory in the plan. Preview and apply `prepare_store_inventory` and `prepare_inventory_reporting` before `prepare_store_reports` if the inventory definitions are missing.

The report and its source page each require View. Downloads also require both Export actions. Inventory valuation additionally requires View stock valuation under Stock overview.

| Reports | Inventory source |
| --- | --- |
| Current stock, low stock, out of stock, inventory valuation | Stock overview |
| Stock movements, damaged and expired goods | Stock movements |
| Expiring products | Expiration tracking |

Start with all branch locations, then choose one warehouse. Stock uses on-hand quantity for active variants in the business catalog. A positive balance at or below the product reorder level is low. Zero and negative balances are out of stock. Valuation includes positive balances only. Expiry includes past dates and the selected horizon in local calendar days. Movement and write-off reports include up to 5,000 recent entries per query. Use a narrower date range for larger ledgers.

## Purchasing and suppliers

Enable ERP_STORE_PURCHASING_ENABLED with Purchasing and Reports in the subscription. If needed, preview and apply `prepare_store_purchases`. Select View on the source page and on the report. Add Export on the report for CSV and Excel downloads.

| Report | Source page | Filters |
| --- | --- | --- |
| Purchase history | Purchase orders | Order date, supplier, location, order status |
| Purchases by supplier | Receiving | Delivery date, supplier, location |
| Outstanding supplier balances | Purchase payments | Supplier, location, payment due, credit available, settled or all |

Purchase history includes drafts. Cancelled orders appear in the list and are excluded from ordered value. Purchases by supplier totals deliveries using the received date.

The balance report uses partially and fully received orders. Each order contributes receipts less payments and return credits. Positive balances and available credits appear separately, so a supplier can appear under both filters. Settled means neither amount remains. Business payments and returns without an order are excluded. Use the business supplier ledger to reconcile unallocated amounts.

For a branch check, receive 150, pay 50 and return 15 on one order. The balance due should be 85. A credit of 3 on another order should remain visible separately. Repeat with a second branch and confirm its records never appear in the first branch's downloads.

## Financial reports

Enable ERP_STORE_EXPENSES_ENABLED and include Expenses in the plan. Both expense reports require View branch expenses and their own View grant. Downloads also require the corresponding Export grant.

- Expense summary groups entries by day, Monday-based week or month.
- Expenses by category shows counts, spending and percentage of the filtered total. The category filter includes historical categories used at this branch.
- Profit and loss uses all categories. Also enable ERP_STORE_SALES_READ_ENABLED, ERP_STORE_INVENTORY_ENABLED and ERP_INVENTORY_OVERVIEW_PILOT_ENABLED with Sales and Inventory in the plan. Grant branch-wide Transactions and Sales returns (View and Include others), Stock overview with cost visibility and the report itself. Downloads also require stock export.

An incomplete totals warning on screen or in the last export row means some branch expenses lack a matching business category. Resolve those assignments before using the totals.

For reconciliation, sell two units costing 5 each for 25 including 1 tax after discounts. Return and restock one for 12.50 including 0.50 tax. Record 3 of expenses. Expect 12 net sales, 5 cost, 7 gross profit and 4 operating profit. A damaged return without restocking leaves cost at 10. Refunds affect the return date. A second branch's expenses must leave these results unchanged.
