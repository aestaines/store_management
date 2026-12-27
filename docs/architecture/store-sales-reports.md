# Store Management sales reports

Enable ERP_BUSINESS_WORKSPACE_ENABLED and ERP_STORE_REPORTS_ENABLED in local development.
With the reports flag enabled the Reports directory lists only authorized sales reports. Other legacy report slugs are blocked during this pilot. Promotion performance remains under Promotions.

1. Include Reports in the business plan. Run `python manage.py sync_page_registry` and `python manage.py sync_operational_capabilities`. Check the previews before applying missing definitions with `--apply`.
2. Run `python manage.py prepare_store_reports`, review the five pages and ten actions, then repeat with `--apply`. This assigns no grants.
3. In position permissions select the relevant report and View. Grant Export separately to allow CSV and Excel. The directory appears automatically with the first authorized report.
4. Select the business and branch in the cashier session. Check Store Management → Reports. Remove Export and retry the saved download link. Remove View and confirm the report vanishes. Repeat with another branch and an excluded plan.

Sales summary uses transaction dates for billed totals and refund dates for payouts. Product and category reports use the sale date and reflect cumulative returns against those items. Payment totals use applied amounts, excluding change. Cashier totals are billed sales before refunds. These reports do not calculate profit or close a register.
