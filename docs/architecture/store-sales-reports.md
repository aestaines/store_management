# Store Management sales and inventory reports

Enable ERP_BUSINESS_WORKSPACE_ENABLED and ERP_STORE_REPORTS_ENABLED in local development.
With the reports flag enabled the Reports directory lists only authorized sales and inventory reports. Other legacy report slugs are blocked during this pilot. Promotion performance remains under Promotions.

1. Include Reports in the business plan. Run `python manage.py sync_page_registry` and `python manage.py sync_operational_capabilities`. Check the previews before applying missing definitions with `--apply`.
2. Run `python manage.py prepare_store_reports`, review the twelve pages and twenty-four actions, then repeat with `--apply`. This assigns no grants.
3. In position permissions select the relevant report and View. Grant Export separately to allow CSV and Excel. The directory appears automatically with the first authorized report.
4. Select the business and branch in the cashier session. Check Store Management → Reports. Remove Export and retry the saved download link. Remove View and confirm the report vanishes. Repeat with another branch and an excluded plan.

Sales summary uses transaction dates for billed totals and refund dates for payouts. Product and category reports use the sale date and reflect cumulative returns against those items. Payment totals use applied amounts, excluding change. Cashier totals are billed sales before refunds. These reports do not calculate profit or close a register.

## Inventory reports

Enable ERP_STORE_INVENTORY_ENABLED and ERP_INVENTORY_OVERVIEW_PILOT_ENABLED with Reports and Inventory in the plan. Preview and apply `prepare_store_inventory` and `prepare_inventory_reporting` before `prepare_store_reports` if the inventory definitions are missing.

The report and its source page each require View. Downloads also require both Export actions. Inventory valuation additionally requires View stock valuation under Stock overview.

| Reports | Inventory source |
| --- | --- |
| Current stock, low stock, out of stock, inventory valuation | Stock overview |
| Stock movements, damaged and expired goods | Stock movements |
| Expiring products | Expiration tracking |

Start with all branch locations, then choose one warehouse. Stock uses on-hand quantity for active variants in the business catalog. A positive balance at or below the product reorder level is low. Zero and negative balances are out of stock. Valuation includes positive balances only. Expiry includes past dates and the selected horizon in local calendar days. Movement and write-off reports include up to 5,000 recent entries per query. Use a narrower date range for larger ledgers.
