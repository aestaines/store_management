# Store Management catalog tools

Enable the existing Business Workspace, Catalog Products and Catalog Configuration flags. On the local development database run `python manage.py prepare_catalog_tools`. Review the eight actions and any retained permission warnings before running `python manage.py prepare_catalog_tools --apply`. No automatic grants or schema changes. The Products page needs an active catalog subscription, branch, page access and View products.

| Workflow | Additional permissions |
|---|---|
| Template | Download import template |
| Preview and confirm | Import products and Create products |
| Import barcode | Create barcodes |
| Import cost | View cost and Update cost |
| CSV or Excel export | Export products |
| PDF | Print product listing |
| Cost column | View cost |
| Archive selection | Bulk deactivate and Deactivate products |
| Restore selection | Bulk activate and Activate products |
| Product conversion | Create or Delete product conversions, independently |
| Product stock | Stock overview page and View stock |
| Movement link | Stock movements page and View stock movements |

## Import

Download the empty workbook from Products or the CSV template from the import page. Use one sheet with no formulas, up to 1,000 rows and 5 MB. Use UTF-8 for CSV. Store SKUs and barcodes as text. Supply a unique SKU, name, existing category name, base unit abbreviation and selling price. Optional subcategories must belong to the selected category. Use active business definitions. Other units must have conversions to the base. Supported tax values are vat (default), exempt and zero. Expiry tracking follows the category requirement even when the file says no.

Preview validates every row. Correct errors and upload again. A successful preview shows the first 25 rows and total count. Confirm within 15 minutes in the same workspace. The server rechecks permissions, references and identifiers before an atomic write. This creates active products with one default variant. It never replaces an existing SKU, creates shared definitions or posts inventory. Use receiving or adjustments for stock.

## Selection and details

Exports use current filters and sorting. Select individual rows or this page to restrict the export. CSV, Excel and PDF show one row per product, using the default variant. Bulk status changes cover selected products across the business, with at most 100 selected per page. Blocked products prevent the whole archive action.

Product details show authorized stock by location at the current branch. Product conversion factors are specific to the product and must connect to its base unit without a duplicate path. Removing a rule is blocked while the product uses multiple units. Creating a conversion does not change historical quantities or change the configured selling and purchase units.
