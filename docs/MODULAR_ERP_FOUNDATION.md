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

## Existing implementation assessment
The master branch already contains RegisteredModule, SubscriptionPlan, BusinessSubscription, BusinessRole and BranchRoleAssignment in apps/core/models.py. Extend apps.core rather than create a duplicate platform app. Reuse module_manifests.py, registry.py, entitlements.py, functional_roles.py and scope.py. Existing registry synchronization is preview-only by default; sync_module_registry --apply persists validated deployment metadata. Navigation remains hardcoded in apps/core/navigation.py. Preserve its authorization predicates while integrating registry metadata. Fresh database setup must verify DB_NAME, migrate, synchronize registry, initialize required roles through the existing supported mechanism, create a superuser, and audit_erp_foundation --strict. Audit success alone does not certify tenant isolation. Do not seed sample business records. Verify onboarding and entitlement enforcement before release.

## Approved identity and authorization design
Four effective internal account categories: platform super administrator, business owner, business administrator and personnel. Do not introduce a global User.role enum for company job titles. A single identity may have different memberships in different tenants. Job positions and organizational units are company-defined; reusable functional roles recommend actions for positions but require explicit authorized assignments. Preserve BusinessRole.recommended_for and BranchRoleAssignment. Effective access must intersect active membership, tenant/branch scope, module entitlement and action grants. Customer portal access is a separate future policy. Fresh installation acceptance must cover owner and administrator onboarding, two-tenant isolation, position recommendations without implicit grants, explicit role assignment and revocation, and direct endpoint denial.

## Approved commercial delivery priority
The first commercial product is a retail/wholesale POS and inventory solution, generating revenue to fund continued ERP development. Prioritize a complete fresh-database cycle: platform admin, business owner and administrator, company/branch/warehouse/terminal setup, personnel and functional access, catalog/pricing/tax, suppliers, purchasing and receiving, stock movements, POS sales/payments, returns, expenses and reports. Preserve tenant isolation and transactional integrity. Release gates include end-to-end stock and financial reconciliation, authorization and tenant isolation, backups and restore, deployment and support documentation, and applicable Philippine invoicing/POS regulatory verification before production use. Defer unrelated ERP modules, social feed, attendance, delivery and online ordering until after the core retail release unless required for a pilot. Do not block the retail release on a complete general-purpose ERP redesign. Product naming, subscription pricing and commercial package boundaries remain proposals until approved.
