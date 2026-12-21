# Hierarchical navigation

## First increment

Migration `core.0017_menu_item` creates an empty platform-wide table. Existing sidebar rendering, search, module settings, subscriptions and personnel grants continue to work independently. No reseeding or account changes are required. Reversing the migration drops the table and any menu data entered since installation.

| Code | Type | Parent | Django destination |
|---|---|---|---|
| dashboard | page | Root | dashboard:index |
| catalog | group | Root | None |
| catalog-products | page | catalog | catalog:product_list |
| catalog-brands | page | catalog | catalog:brand_list |

Use stable, unique slug codes across deployments. A root has no parent. A group can contain groups or pages. A page must use a destination in the existing navigation registry. Raw URLs and unregistered actions are rejected. Sort siblings by sort order and then code. Labels, description, icon and keywords are presentation data. Module links are optional for shared groups and common links. Deleting a referenced group or module raises ProtectedError.

Use model save for structural writes. It validates the ancestor chain and locks the small configuration table during hierarchy edits. QuerySet.update, bulk operations and raw SQL bypass application validation. The database enforces unique codes, foreign keys and the group/page route shape. Cycles and trusted destination membership require application checks.

## Register the initial menu

After migration 0017, preview, apply and verify with the same database selected.

```powershell
python manage.py sync_module_registry --menus
python manage.py sync_module_registry --menus --apply
python manage.py sync_module_registry --menus
```

The initial definitions include 18 modules and 44 menu rows (6 groups and 38 pages). No business, employee or subscription is required. The final preview should report zero changes and zero menu additions. Without `--menus`, the original command continues to synchronize modules only.

The command synchronizes deployment modules and imports the full trusted NAVIGATION list in one transaction. It uses explicit group codes and page codes derived from Django route names, with an optional menu_code override. For example, the Products page is `page-catalog-product_list` under `group-catalog`. Pages without a manifest mapping have a null module. New entries start with source defaults. Existing MenuItem placement, visibility, labels, ordering and icons are retained. RegisteredModule display overrides remain in their original fields. The live sidebar continues to use its existing logic.

Resolve invalid destinations, duplicate routes or conflicting identities in the source and database before retrying. Failed imports roll back both registries. Unmanaged menu codes are reported and retained. Never infer permissions from a stored link.

## Next increments

1. Bind resource actions to stable capability identifiers independently of menu IDs. Moving Products between groups must preserve grants. Treat missing mappings as unavailable for protected pages. Keep a separate explicit list of self-service routes.
2. Resolve tenant, subscription, assignment, role, overrides and request scope before producing links. Only render active, visible entries with visible ancestors. Omit groups with no allowed children. Build search from the same authorized tree and preserve branch selection. Recheck action and field access on each request including exports.
3. Migrate Products first. Confirm owner and cashier share a template while cashier stock stays branch scoped and cost remains separately protected. Test revoked permissions, foreign branches and unavailable modules.

## Verification

Run `python manage.py test apps.core.test_menu_item apps.core.test_menu_registry` and `python manage.py makemigrations --check`. Exercise migration rollback only on a disposable database.
