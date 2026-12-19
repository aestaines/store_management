# EF-C deployment registry pilot

This pilot inventories four entry points in two code-defined plugins. Plugin versions describe the pilot manifests. A module key combines publisher, plugin and module. Append the action name to identify an action. Keep identifiers stable across label changes.

| Module | Action | Existing permission reference |
| --- | --- | --- |
| aes.platform.help | view | No mapping |
| aes.platform.dashboard | view | accounts.view_dashboard |
| aes.platform.organization | view | No mapping. Existing business checks remain mandatory. |
| aes.retail.pos | open | accounts.use_pos |

References are descriptive. Missing mappings confer no access. No grants, entitlements, sidebar entries or business records are created. Availability records deployment only. Never authorize from these rows or visibility flags.

## Deployment rehearsal

1. Back up the database and review `python manage.py migrate --plan`. Apply the additive core migration using `python manage.py migrate core`.
2. Run `python manage.py sync_module_registry` to preview. Investigate unexpected disables before applying. Use one deployment writer.
3. Run `python manage.py sync_module_registry --apply` and preview again. Expect zero changes. Run `python manage.py test apps.core.tests.test_module_registry`.
4. Restore the previous definitions and synchronize again to revert a manifest change. Removed modules stay stored as unavailable. Reversing the initial migration drops the registry and its presentation settings. Preserve a backup.

Only parameter-free namespaced entry routes are supported here. Extend coverage and review per-action scope, setup prerequisites, plugin compatibility and lifecycle before integrating entitlements or publishing menus. Rehearse on a populated MySQL or MariaDB copy before release.
