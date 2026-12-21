# Resource capability editor

Business owners can open Organization Management > Job Positions > Resource capabilities for an active position in their business. The editor groups registered resource/action combinations by module and filters them using the current subscription entitlement snapshot. Setup readiness is not required for configuration.

Search and selected-resource filtering affect visibility only. Bulk selection affects visible resources within the chosen scope. Hidden search selections remain submitted. Grants unavailable under the subscription or registry are preserved by the save service.

The endpoint requires authentication and primary business ownership, uses CSRF-protected POST forms and a signed review revision bound to actor, tenant and position. The transactional save rechecks ownership, active position, current eligible IDs and reviewed selection; changes are audited. Delegated administrators are excluded until exact resource/action delegation is defined.

This is configuration only: legacy position permissions and production authorization remain unchanged. No schema migration is introduced by this UI batch.

Acceptance checks: owner navigation, cross-tenant denial, nonowner denial, entitlement filtering, select/clear at each scope, preservation of hidden selections and unavailable grants, stale or tampered revision rejection, save/reload, audit trail, mobile and desktop layouts, light/dark/system themes. Automated tests in organization.test_position_capabilities mock entitlement decisions; real subscription and browser integration require additional verification.
