# Modular ERP foundation

Status: approved direction; implementation pending.

## Architecture
Retain Django business applications, BusinessEntity membership, branch assignments and existing backend permission checks. Introduce a platform registry for modules, features and hierarchical navigation. Registry entries reference deployed named Django routes and existing permissions; never execute database-supplied code. Module visibility is not authorization.

## Incremental delivery
1. Inventory existing navigation, route names, permission semantics and tenant context. Preserve OR semantics for existing permission lists and special platform/business/organization administration predicates.
2. Add registry models and deterministic data migrations seeded from a frozen snapshot of existing navigation. Stable unique codes, ordering, parent relationships, activation and dependency validation. No destructive migrations.
3. Implement an access resolver with platform availability, business entitlement, existing permissions and branch scope. Initially preserve existing business access; do not impose unapproved subscription restrictions. Enforce feature restrictions at backend entry points before enabling configurable entitlements.
4. Switch navigation to database-backed hierarchy with parity tests; keep active route matching, POS CTA and help access. Do not silently fall back to unrestricted navigation on registry failure.
5. Add platform administration and scoped business configuration, audit changes and prevent dependency violations. Protect platform administration from tenant users.
6. Add subscription plans after package definitions are approved. Cache navigation only with reliable invalidation for entitlement, membership and permission changes.
7. Refactor global appearance using existing preferences: quick light/dark/system switch, palette settings drawer, coordinated surfaces and responsive sidebar. Validate all modes, mobile and desktop.
8. Integrate existing modules incrementally; redesign personnel after shared layout is stable.

## Release gates
Migration on fresh and existing databases; navigation parity for existing roles; direct URL/API denial for unauthorized users; cross-tenant isolation; permission revocation; dependency validation; existing POS and inventory regression tests; browser UI tests. Use feature branches and PR checks before merging. No database reset required by this design. Subscription feature matrix and final schema remain subject to implementation review.
