# Module resources

Migration `core.0018_module_resource` adds the empty `core_moduleresource` table. It leaves registered modules, navigation, subscription plans, job positions and personnel grants unchanged. No new menu controls appear.

## Identity

A registered module owns resources through its `resources` relation. For example, the module `aes.retail.catalog` could register `products`, `variants` and `barcodes`. The same short code can appear under a different module. A resource can exist without any sidebar link.

| Field | Rule |
|---|---|
| module | Required registered module. Resource rows protect it against deletion. |
| code | Unique within the module. Start with a lowercase ASCII letter and use lowercase letters, digits and underscores. |
| name and description | Editable display metadata. |
| sort_order | Lower values appear first within the module. Code breaks ties. |
| is_active | Availability metadata for future capability registration. This field grants no access. |

Keep the module and code stable when changing labels, moving pages or translating navigation. Use model save to enforce identity and format. Bulk writes and direct updates bypass model validation. The database also enforces uniqueness and nonempty codes.

## Verification

Run `python manage.py migrate` followed by `python manage.py test apps.core.test_module_resource apps.core.tests.test_populated_upgrade`. The menu sync command still manages only modules and menus. Resource synchronization and action grants are separate future steps. Rollback drops the resource table, so rehearse it only on disposable databases.
