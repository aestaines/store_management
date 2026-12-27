# Store Management inventory review

Use the current business and operational branch. The warehouse code is unique within its branch. A different branch may reuse the code. Check both the branch and the location when reviewing stock.

| Page | Filters and behavior |
| --- | --- |
| Stock overview | Search by product, SKU or barcode. Filter by location, category, subcategory, brand and stock level. Select a SKU to inspect location and batch balances. |
| Stock movements | Search by product, SKU, batch, reference or note. Location history retains the variant when changing filters. Reset to see all variants. Type and dates narrow the list. |
| Adjust stock | The shortcut needs the adjustment grant. Verify the location, variant, quantity and reason before posting. Batched rows omit this shortcut. |
| Transfers | Filter by source, destination, number or note and creation dates. Both locations must be accessible. |
| Counts | Filter by warehouse, status, number or note and creation dates. Starting, saving, applying and cancelling are separate operations. |
| Expiration tracking | Search by product, SKU or batch with category, warehouse and expiry window. The same search applies to downloads. |

## Local setup

With the business workspace, overview and store inventory flags enabled, preview sync_operational_capabilities and then run it with --apply if needed. Repeat with prepare_inventory_reporting in local development. Review grants in the unified permission editor. No stock migration or reseeding is needed.

- Stock overview requires View stock. View stock valuation adds cost value to the page and any permitted download. Export stock overview is independent.
- Stock movements requires View stock movements. Export stock movements is independent and excludes unit cost.
- The ledger check requires movement access. It compares signed changes from zero and recorded balances per batch and location. Missing opening records can cause a difference. Investigate before making corrections. No automatic correction is performed.
- Downloads include all matching rows across pages. Verify a restricted position and an authorized position, then switch branches and repeat with an identically coded warehouse.
