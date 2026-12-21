# Catalog tenant isolation

Owner module entitlement is not sufficient to authorize legacy catalog writes. Products already have a business foreign key; variant and barcode identifiers are unique per business key. Categories, brands and units currently have global uniqueness; subcategories inherit category scope and general conversions are shared.

## Proposed migration sequence

1. Add nullable tenant ownership to category, brand and unit records. Preserve existing shared records until their references have been inventoried.
2. Clone shared reference data per consuming tenant and remap product and subcategory references using an explicit, repeatable migration. Review references from other modules before removing global uniqueness. Never infer ownership from the current logged-in user.
3. Introduce tenant-local uniqueness and validate all product reference relationships, including purchase/selling units and general conversions. Keep legacy unowned records inaccessible to tenant mutations.
4. Scope forms, importers, seeders, list/detail views, exports and deletion services to the validated tenant. Reject cross-tenant submitted identifiers.
5. Enable owner catalog navigation and direct routes together only after isolation tests pass. Test two businesses with identical category names, SKUs and barcodes, cross-tenant read/write denial, suspended subscriptions and branch switching.

No schema changes are made by this document. Existing shared references and migration compatibility must be verified before implementation. The legacy global store scope helper also requires separate review before operational modules can be enabled.
