# EF-C deployment registry

The first-party manifests define 17 modules and 46 action identifiers. Inspect the definitions with `python manage.py sync_module_registry --manifest`. This reads code and resolves named routes without querying registry tables. It can run before migration. The output describes deployment metadata only.

| Plugin | Modules |
| --- | --- |
| aes.platform | help, dashboard, organization, personnel, users, settings, audit |
| aes.retail | pos, catalog, inventory, suppliers, purchases, customers, sales, promotions, expenses, reports |

Append the module and action to the plugin key, for example `aes.retail.inventory.transfer`. Keep identifiers stable across label changes. The module route is a parameter-free entry point. It does not describe every endpoint.

## Permission boundaries

The actions map references the 26 global Django permission codes. The delegates map separately references the 24 business permission codes. References are descriptive and do not imply equivalence. For example, processing a return and approving a return are separate responsibilities. An unmapped action or a planned action such as closing a register is never a grant. Mapping coverage does not establish endpoint coverage or implementation.

Neither registry sync nor manifest inspection publishes menus, creates roles, changes existing grants or authorizes requests. Continue using existing restrictions. Future checks must enforce tenant, branch, resource, plan, account and transaction rules independently.

## Deployment and setup

Version 1 of the internal manifest contract requires publisher, semantic version in numeric three-part form, lifecycle status, named routes, known permission codes and acyclic dependencies. A plugin with an incompatible contract fails validation before sync. Only released and deprecated definitions are considered deployable. Deprecation preserves existing availability. Planned, development, testing, beta, maintenance and retired states make modules unavailable, including transitive dependents. Help must remain deployable. Removing a plugin retains its rows and display preferences. These policies affect registry metadata only.

Setup codes describe proposed prerequisites for the later readiness service. They are not evaluated against business records here. An owner can begin organization setup with an active business and no personnel. POS additionally lists a branch, warehouse, default warehouse, operator primary branch and terminal. Validate these defaults during EF-D. The registry does not install executable packages or change the subscription plan.

## Deployment rehearsal

1. Back up the database and review `python manage.py migrate --plan`. Apply the additive core migration using `python manage.py migrate core`.
2. Run `python manage.py sync_module_registry` to preview. Investigate unexpected disables before applying. Use one deployment writer.
3. Run `python manage.py sync_module_registry --apply` and preview again. Expect zero changes. Run `python manage.py test apps.core.tests.test_module_registry`.
4. Restore the previous definitions and synchronize again to revert a manifest change. Removed modules stay stored as unavailable. Reversing the initial migration drops the registry and its presentation settings. Preserve a backup.

Rehearse on a populated MySQL or MariaDB copy before release. Review per-action scope and endpoint parity before integrating entitlements or publishing menus.
