# Business catalog configuration

Use an isolated development database and back it up before migrating. Migration catalog.0005 replaces global uniqueness with per-business constraints. Reversing the migration after different businesses reuse a name, code or abbreviation requires reconciling duplicates first.

Enable ERP_BUSINESS_WORKSPACE_ENABLED, ERP_CATALOG_PRODUCTS_PILOT_ENABLED and ERP_CATALOG_CONFIG_ENABLED. The plan must include Catalog. Run migrate, then preview sync_page_registry, sync_operational_capabilities and prepare_catalog_config in order. Run each again with --apply after reviewing its output. The preparation command activates five pages and 24 actions on local development MySQL or MariaDB. It assigns no grants. Existing page permissions may block route expansion. Review any such warning before proceeding.

In Store Management → Catalog select Categories, Subcategories, Brands, Units or Unit conversions. All branches of a business use the same setup. Grant view plus the required actions in the unified editor. Use an active parent for each subcategory. Unit conversions use both directions automatically. Set the base, selling and purchasing units when creating a product. The existing product editor preserves historical units.

Existing unowned definitions are not assigned to a tenant automatically. Legacy references used by this business remain available in product forms. New setup lists manage only records owned by this business. Do not disable the product pilot once business-owned setup exists. The global legacy catalog is blocked to prevent exposing tenant data.

## Acceptance

1. Add Grocery (GR), Rice under Grocery, and a brand. Check duplicate names and codes in one business and reuse across businesses.
2. Add Piece (pc) and Case (cs). Define one case as 24 pieces and verify the inverse cannot be added again. Add Kilogram (kg) with fractional quantities enabled.
3. Add a product with Piece as base and Case as purchase unit. Check generated SKU prefix. A purchase unit unrelated to the base must be rejected.
4. Confirm a second branch sees the same setup. Switch businesses and check that previously opened forms cannot save.
5. Revoke create and edit, verify both buttons and direct submissions. Check in-use records cannot be removed and an active subcategory prevents parent deactivation.
