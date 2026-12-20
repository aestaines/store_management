# EF-E functional role pilot

This service previews proposed role actions. It does not authorize requests, change existing groups or override the restricted personnel middleware.

## Scope and decisions

- The verified active primary owner must hold an active owner membership. Platform superusers and delegates cannot manage these roles in this pilot.
- BusinessRole stores a business-specific name and a reviewed set of registered actions. Cashier proposes POS open, hold and resume. Stock viewer proposes catalog and inventory viewing. Sales viewer proposes sales viewing. Copying and editing a template leaves the original unchanged.
- BranchRoleAssignment binds a role to one active personnel membership and one explicitly assigned active branch of the same business. A person may have multiple roles at that branch. Configure other branches explicitly. No title, primary branch or legacy group grants a role.
- Use save_role and set_assignment in apps/core/functional_roles.py for audited writes. Repeating an unchanged assignment creates no extra event. Revocation remains possible after removing branch access. Saving a shared role changes the preview for every active assignee.
- preview_actions is an internal comparison tool. It checks current membership, branch assignment, registered actions and subscription, and subtracts matching explicit deny codes. Individual allows are ignored. Setup readiness and transaction restrictions are separate checks.

## Rehearsal and release boundaries

Core 0003 adds two empty tables. No existing role, position, user or grant is migrated. Back up a protected copy, review the migration plan and apply the full migration chain. Follow EF-D_SUBSCRIPTIONS.md for registry and subscription preparation. Run python manage.py test apps.core.tests.test_functional_roles.

## Position recommendations and reapproval

Core 0004 adds an empty link table between positions and roles. A verified owner can use set_position_recommendations to replace a position's suggested roles. An empty list clears them. The suggested_roles service considers the current active position, membership, branch eligibility and subscription. It omits roles already assigned on that branch. Neither service writes assignments. Changing titles leaves existing roles intact and requires a separate access review.

The staff membership deactivation service closes all active role assignments for that membership. The business branch and legacy store assignment removal services close assignments for that person at the removed branch. Removal and audit writes share a transaction. Restoring the account or branch through those workflows requires explicit owner reassignment before those roles can appear in the preview again. Subscription suspension is temporary and does not erase assignments.

Before enforcement, finish mapping legacy overrides, delegated grant limits, role change impact review and account paths outside these services. Direct database edits and simple active-flag toggles bypass removal hooks. Reconcile dormant assignments on a populated copy before cutover. Verify direct endpoint parity. The pilot has no live permission matrix or automatic role conversion.

## Owner role planner

Sign in as the primary owner. Open Organization Management → Job Positions and select the shield icon (Plan roles) beside an active position. The page shows examples if the registry and subscription are unavailable. For an isolated test business follow the [subscription rehearsal](EF-D_SUBSCRIPTIONS.md) first. No business is automatically enrolled.

1. Select Cashier, Stock Viewer or Sales Viewer when available, or start blank. Adjust the name and actions. Create and recommend saves a reusable role and links it to this position in one transaction.
2. To reuse a business role, check it in the recommendations table and save. To remove a recommendation, uncheck it and confirm removal. The role remains available for other positions.
3. If a plan or role changes while the page is open, reload and review the current recommendations. Remove unavailable recommendations before adding new ones.

Only the current verified primary owner may use this screen. The planner does not assign people to branches, grant POS access, change navigation or replace account restrictions. A branch assignment and a separate access review are still required.
