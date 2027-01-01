# Catalog variants and labels

Use an active business, assigned branch and a plan that includes Catalog. Enable the existing workspace, Catalog Products and Catalog Configuration flags. Preview `python manage.py prepare_catalog_variants` and check the database. On local development MySQL or MariaDB run `python manage.py prepare_catalog_variants --apply`. This prepares seven actions without assigning any grants. Resolve retained grants before activating a disabled capability.

In the unified editor grant Products view and only the actions needed. In Products open the product details. The parent must be active.

| Action | Checks |
|---|---|
| Create product variants | New non-default variant and unique SKU |
| Update product variants | Edit name, SKU and selling prices. The default variant also requires Update products. Cost requires both View cost and Update cost. |
| Deactivate product variants | Additional variants only. Clear outstanding stock, reservations, open counts and orders first. |
| Activate product variants | Additional variants only. The default follows product status. |
| Create barcodes | Add a scanned value or generate an internal EAN-13. The first code becomes primary. |
| Delete barcodes | Removing the primary promotes the oldest remaining code. |
| Print barcode labels | Active variants only. Preview 1–60 copies. Valid EAN-13 values render as bars. Other codes display as text. |

Changes apply across the business. Use separate permissions for individual workflows. Test a view-only employee, separate barcode and printing grants, and a second business with the same SKU. Confirm a physical test print scans on the target printer before using a sheet.
