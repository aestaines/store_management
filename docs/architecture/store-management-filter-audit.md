# Store Management filter audit

Compared original master 8f9b2168 with ERP workspace 14505e7e. This is a source comparison of Django list views, guards and active workspace replacements. Unchanged means the same filtering logic was found. It does not establish that the page is enabled for a particular plan or that every browser layout has been checked.

| Page | Filters and outcome |
|---|---|
| Dashboard | No direct list filters found in dashboard/views.py. Dashboard data stays scoped by the workspace. |
| Categories | Search and status retained. Added expiry requirement. |
| Subcategories | Restored parent category alongside search and status. |
| Brands | Search and status retained. |
| Units and conversions | Original combined list had no explicit filters. Separate pages have search, plus status on Units. |
| Products | Restored multiple categories, subcategories and brands, tracking flags, tax, senior/PWD and BNPC eligibility, default selling price range, stock and sorting. Name, brand, SKU, barcode and active/archive remain. Stock is branch-only with Stock overview access. Cost sort requires cost access. |
| Product cleanup | Original search and eligibility exist only on the legacy page. Cleanup remains outside the reviewed product workspace. |
| Stock overview | Search, category, level, store and location retained. The workspace fixes the branch and validates category ownership. |
| Movements | Search, type, location, date range and variant link retained. |
| Transfers | Search, source and destination retained. The selected branch must participate. |
| Adjustments | Single-record workflow. A legacy variant prefill is not an authorized branch selector. |
| Counts | Store and warehouse retained. |
| Expiration tracking | Store, warehouse and expiry window retained. Added category to the shared list and export query. |
| Suppliers | Restored status, email search and balance due. Balance filtering requires payment access and uses the business balance. |
| Purchase orders | Restored supplier and order dates alongside search and status. |
| Receiving and purchase returns | Receipt, order or supplier search where applicable. No additional original list filters found. |
| POS | Product lookup and held-cart inputs are part of checkout. No list filters changed. |
| Transactions | Restored customer search, payment method, date range and branch cashier. Only users with branch-wide access can filter by another cashier. |
| Held sales | Label search in the workspace. Cart visibility remains permission dependent. |
| Sales returns | Search retained. |
| Payment proofs | Status retained. Original defaults to pending, workspace defaults to all authorized proofs and supports receipt search. |
| Invoice series | Restored status and scope alongside prefix/document search. Draft setup requires primary ownership, invoice manager permission, synchronized routes and a verified approval. No activation or number allocation in this change. |
| Customers | Search and status retained. |
| Promotions | Original view retains search, status and scope. Promotion report retains dates, store, status and search. |
| Expenses | Original view retains search, category and dates. |
| Reports | Original report view retains dates and export format. Individual report builders are outside this list-view comparison. |
| Settings | Registration, branch, location and terminal lists use scoped panel search. Regulatory approvals retain status and scope. |

## Rollout and checks

Migrate catalog 0006. Enable the business workspace, catalog products and catalog configuration flags. Preview prepare_catalog_variants, then use --apply on local development MySQL. No automatic grants. Assign Products view and Create product variants. From product details add a non-default variant with an independent SKU. Existing edit, barcode, import and bulk operations retain their previous restrictions.

Test with two businesses and a restricted employee. Pick a parent, change it and verify the old child disappears. New products in a category requiring expiry also track batches. Existing products and stock have no automatic conversion. Legacy unowned references may remain on their original records. New workspace setup and product choices use business-owned records. Check another business cannot be selected through a direct submission. Compare filtered counts with pagination and expiry exports.
