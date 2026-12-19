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

Before enforcement, complete mapping of legacy overrides, delegated grant limits, role change impact review, position recommendations and lifecycle integration. In particular, losing eligibility hides proposals without deleting the assignment. Reopening eligibility can restore them. Require explicit revocation or reapproval during account transitions before cutover. Validate populated data, scope and direct endpoint parity. No live UI, permission matrix, or automatic role conversion is included.
