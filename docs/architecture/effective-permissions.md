# Effective permission resolver

This additive batch introduces internal decision functions without changing existing views, menus, database schema or production authorization.

## Decision functions

- resolve_personnel_grant: checks current active user, active tenant staff membership and lifecycle, current active position, explicit active resource/action grant and enabled module. No legacy role fallback.
- resolve_entitled_personnel_grant: additionally checks current subscription entitlement, but not operational readiness.
- resolve_personnel_permission: checks explicit grant, active branch assignment when a branch is supplied, current entitlement and module setup readiness.
- resolve_tenant_administration: recognizes current owner or delegated administrator membership, excluding platform superusers. It is not authorization for individual administrative actions.

## Integration contract

Derive tenant and branch scope from trusted server-side objects. For branch-scoped operations always supply the actual branch, even when the module manifest does not require branch setup. Validate warehouse, terminal and record ownership independently. Do not expose intermediate grant decisions as authorization. Existing delegated administrative permission checks remain mandatory. Administrative membership alone does not confer operational grants in this resolver. Owner/admin operational workflows and any migration from legacy permissions must be explicitly designed before switching production views.

Evaluate on each request; do not cache grants across requests. Deny on missing or inactive membership, position, grant, entitlement or required setup. Do not treat menu visibility as a security boundary. Platform administration is a separate path.

## Verification and limitations

Run Django configuration and migration checks and apps.core.test_effective_permissions. Focused tests cover explicit grants, lifecycle, tenant isolation, missing subscription, unassigned branch, setup and administrative membership. Some readiness decisions are mocked; real active subscription and positive branch integration coverage remain follow-up work. No database migration is expected.
