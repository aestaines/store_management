# Resource capabilities

Migration core.0020_resource_capability creates an empty core_resourcecapability table. It does not seed actions, change menus, grant permissions, or alter subscriptions.

## Model

ResourceCapability connects ModuleResource to CapabilityAction. It describes an operation supported by a resource, not an entitlement or a personnel grant.

- The resource/action pair is unique, including inactive mappings.
- Both foreign keys use PROTECT to preserve referenced dictionary records.
- The pair is immutable through model save; deactivate a mapping rather than repurposing it.
- is_active defaults to true. It does not change current authorization.
- Timestamps record creation and modification. No default Django permissions are generated.

Model save calls full_clean. Bulk writes and direct updates bypass model validation; database uniqueness and foreign keys still apply. Use model save for registration changes.

## Future authorization integration

For example, catalog products may support view, update, export and view_cost independently. A mapping does not grant any of these operations. Future enforcement must check module availability, subscription entitlement, active resource/action/mapping, tenant membership, applicable branch scope and explicit effective grants. Missing grants must not imply access. Existing authorization remains unchanged until a separately tested integration is introduced.

## Verification

Run:

    python manage.py makemigrations --check --dry-run
    python manage.py migrate
    python manage.py test apps.core.test_resource_capability apps.core.test_module_resource apps.core.test_capability_action apps.core.tests.test_populated_upgrade

The populated upgrade rehearsal uses a disposable test database. Reversing 0020 drops the mapping table and its rows; do not rehearse reversal on production data.
