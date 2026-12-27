# Store Management minimart demo

Use a backed-up local development or test MySQL/MariaDB database with catalog migration 0005 applied. Use existing business, branch and warehouse codes. The default warehouse is selected unless you specify --warehouse-code. The command does not create accounts, change subscriptions or give users access.

```powershell
$seedArgs = @("--database-name", "aesbizniz_erp", "--business-code", "MART", "--store-code", "MAIN", "--products", "1000")
python manage.py seed_store_management @seedArgs
# Check the target and counts before applying
python manage.py seed_store_management @seedArgs --apply
python manage.py seed_store_management @seedArgs
```

Use 1 to 1000 products. The first 278 come from the minimart catalog, followed by numbered examples for volume testing. Prices are illustrative. Search for [SM] or SM-0001. The command creates business-owned Demo categories, subcategories, brands and units, general and product conversions, SKU and EAN-13 identifiers, opening movements, low stock, expiry batches, four suppliers and five customers. It adds one draft purchase order and one inactive branch promotion on the initial run. To include a PHP 150 expense, supply --expense-category with an existing active category name in both preview and apply. This affects expense reports.

Use the same warehouse on repeat runs. Increasing the count adds the missing products. Lowering it never removes data. Previously consumed stock stays consumed. Identifier conflicts and unmatched opening entries abort the run. Resolve conflicts manually or restore the development backup. Keep the demo identifiers and names intact. Do not mix this dataset with production inventory.

Try receiving the draft order through the normal approval process, selling SM-0001 in the POS, returning it, and comparing the ledger against stock and reports. No invoices, payments, completed sales, staff activity or approvals are fabricated. The seeder does not change configuration flags, terminals or number series.
