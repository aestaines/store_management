# Job position capabilities

The additive organization.0007 migration depends on organization.0006 and core.0020. It creates an empty grant table. Existing JobPosition.access_policy values and authorization behavior are unchanged.

## Scope and lifecycle

JobPositionCapability links a tenant-owned position to a shared ResourceCapability. The unique pair includes inactive records. References are protected and identity is immutable through model save. Revocation deactivates the row. Bulk writes bypass model validation and must not be used for ordinary grant management.

The internal set_position_capability primitive requires a trusted business scope and is not an actor authorization boundary. Use replace_position_capabilities for authorized bulk replacement. It checks active tenant ownership or administrator membership, rejects platform administrators, validates position scope, checks active capability dictionaries and subscription entitlement, and records changes in the audit log. The business and position rows are locked in one transaction. An empty selection revokes all current grants for an active position.

## Limitations

These are explicit position grants, not effective authorization. No UI or API is exposed in this batch. Future enforcement must recheck current subscription, active dictionaries, active position and personnel membership, branch scope and applicable overrides at use time. Subscription changes do not automatically erase stored grants. Existing administrative membership is the authority for this service; finer delegated administration policy must be considered before exposing the service.

## Verification

Run makemigrations --check --dry-run, migrate and the focused tests in apps.organization.test_position_capabilities and apps.core.tests.test_populated_upgrade. Focused entitlement tests mock subscription decisions; real subscription integration needs additional coverage. Reversing the migration removes the new grant table; never rehearse reversal on production data.
