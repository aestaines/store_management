# Secure business workspace and login verification

Approved direction, 2026-12-23. Implement incrementally before Catalog PBAC.
Dashboard pilot remains unchanged until replacement paths are reviewed.

## Workspace contract
Business is the primary tenant context; branch is secondary and optional only
for explicitly business-wide or setup routes. Platform sessions remain separate.
After authentication, select an authorized business (automatic for one,
explicit selection for multiple), then an eligible branch or setup destination.
Never render tenant records before context validation. Navbar identifies both
business and branch; switch business via modal and branch within current business.
Validate membership, lifecycle, branch assignment, subscription and PBAC on
each protected request. Switching is CSRF-protected POST; reject arbitrary IDs,
clear stale workspace state and re-resolve permissions, notifications and landing.
Protect active POS transactions and unsaved forms. Review multi-tab behavior:
session-wide switches must not cause stale forms to mutate another tenant.
Do not relax the existing single-personnel-membership guard until all affected
queries and identity invariants are reviewed.

## Authentication policy
Required / Optional / Disabled. Proposed defaults: platform administrators,
business owners and business administrators Required; personnel Optional.
Platform minimum cannot be weakened by tenant or personal settings.
Use strongest applicable policy for privileged identities; re-evaluate on
workspace entry and privilege changes. Optional personal enrollment requires
verified email. Initial rollout must preserve access until verified email,
delivery and secure recovery readiness are confirmed; do not silently bypass
mandatory challenges. Platform recovery must be designed and tested first.

## Email verification
Password validation precedes a restricted pre-authentication challenge, not a
fully authenticated session. Six-digit cryptographically random code, keyed
digest with separate secret, five-minute expiry, five attempts, 60-second
resend cooldown. Bind to account, purpose and pending session; atomically
consume once, invalidate old codes on resend, enforce aggregate account/IP
limits across challenges. Never log codes. Rotate session on completion.
Reject protected views and APIs during pending authentication. Revalidate
account and policy before completion. Delivery failure fails closed; provide
audited recovery. Protect email and security policy changes with reauthentication.
Email verification is not phishing-resistant; plan TOTP and passkeys later.

## Delivery sequence
1. Inventory authentication, session, tenant and branch consumers; establish
   migration compatibility and threat model.
2. Add workspace resolver and selection in shadow mode with cross-tenant tests.
3. Add policy and challenge persistence, recovery and delivery readiness.
4. Integrate login verification, selection and switching; keep rollout opt-in
   until acceptance and recovery checks pass.
5. Verify sidebar, backend, login destinations, revocation, stale forms,
   multiple tabs, POS locks, email failures, replay, expiry and rate limits.
6. Local UI acceptance and explicit rollout; then resume Catalog PBAC.

No production policy activation, automatic grant conversion or database reset
is authorized by this design document.

## Approved architecture extension — multi-application ERP (2026-12-26)

This extension supersedes the earlier universal branch-first landing sequence and
the earlier delivery sequence where inconsistent. Authentication, tenant isolation,
OTP, recovery, revocation and stale-form protections above remain mandatory.
Approval is for design and incremental development, not production activation.

### Platform and application boundaries

Use a modular monolith: one Django deployment and shared tenant-aware foundation,
with independently registered business applications. An application is a navigable
workspace with its own dashboard, sidebar, submodules, routes, capabilities,
operational context and release lifecycle. A suite is a commercial/navigation
grouping of applications, not a duplicated implementation. A submodule is a
functional area within an application; capabilities authorize individual actions.
Do not require separate databases, logins or deployments per application.

Shared platform services: accounts, OTP, business membership, organization,
subscriptions, capability resolution, registry, workspace, audit, notifications,
theme and profile. Platform administration remains separate from tenant operations.

### Login and workspace flow

Authenticate -> authorized business selection (automatic for one, explicit for
multiple) -> business home/application launcher -> application workspace ->
application-specific operational context when required. Business selection precedes
tenant data rendering. A branch is not universally required at login: HRIS and
payroll may operate at authorized business scope, inventory may require warehouse
scope, and POS requires authorized branch and terminal. Business-wide access must
be explicitly authorized, never inferred from a missing branch. Switching apps
preserves only valid context; switching businesses clears tenant-dependent context,
cached grants and destinations. Protect active transactions and unsaved forms;
validate stale tabs and submitted context server-side. Platform administrators
land in platform administration, not tenant operational workspaces.

### Registry and navigation contract

Extend the existing registry after inventorying its schema; avoid parallel sources
of truth. Each application declares stable key, display name, icon, suite membership,
dashboard route, navigation groups/order, actual capabilities, dependencies,
subscription entitlement, supported/required scope and release status. Navigation
is registry-driven and filtered by effective authorization. New capabilities default
deny. Unimplemented applications/actions are not grantable or launchable.
Business home shows authorized released applications, favorites/recent apps as
future optional enhancements, and appropriate business administration links.
Provide a persistent application switcher and business identity; show branch,
warehouse or terminal selectors only when relevant. Preserve consistent navbar,
themes, notifications, profile, accessibility and responsive behavior. Each app
has its own sidebar and dashboard; do not accumulate all ERP menus in one sidebar.

### Application and suite map (target, not implementation status)

- Retail: POS/sales, catalog, inventory, procurement, customers, promotions.
- Human capital: HRIS (employee records, recruitment/job postings, applicants,
  onboarding, performance, training, offboarding); timekeeping/attendance
  (schedules, shifts, logs, overtime, leave, timesheets); payroll (salary,
  periods, processing, deductions, contributions, payslips).
- Finance: accounting, expenses, budgeting, financial reports.
- Supply chain: inventory/warehousing, procurement, delivery/logistics.
- Commerce: online store, orders, customer portal.
- Collaboration: internal mail, chat, announcements, calendar.
- Business administration: organization, personnel access, permissions, settings.
- Business intelligence: executive dashboard and authorized consolidated analytics.

Suite membership can overlap; use the same application identity and underlying
data. Final submodule boundaries and dependencies are reviewed per release.

### Authorization and integration

Access requires released/registered application, active business entitlement,
active membership, effective action capability and valid operational scope.
Subscription grants availability, not personal authorization. Position templates
and authorized personnel overrides remain distinct from job titles. Enforce
authorization at views, APIs, queries, mutations, exports and file downloads;
hidden navigation is not a security boundary. Recheck after revocation or plan
changes. No tenant operational access for platform administrators by default.
Integrate through explicit service contracts and tenant-scoped identifiers:
HRIS owns employee records, attendance owns time records, payroll consumes approved
time and compensation, accounting consumes approved postings; POS and procurement
use inventory services. Avoid duplicate master records and uncontrolled cross-app
writes. Define transactional consistency, idempotency and audit for integration.

### Delivery and acceptance roadmap

1. Preserve and review the existing business workspace batch (reported 53 targeted
   tests passed and 24 manual UI checks passed; local changes not independently
   reviewed or committed at approval).
2. Inventory existing registry, routes, subscriptions and capabilities; design
   application metadata, launcher, switcher and application context contract.
3. Implement dynamic app-specific navigation and dashboards incrementally behind
   reviewed rollout controls. Test zero/one/multiple authorized apps, direct URLs,
   plan downgrade, revoked grants, cross-tenant IDs, stale tabs and scope changes.
4. Integrate existing retail modules without rebuilding working features or
   resetting databases. Verify POS terminal locks, inventory scope, existing
   routes, migration compatibility, desktop/mobile and all themes.
5. Complete commercial POS release and independent regulatory validation.
6. Expand HRIS, recruitment, attendance, payroll, accounting and other apps
   incrementally with explicit dependency and acceptance gates.

Each batch requires source review, scoped automated tests, CI, UI acceptance,
documentation and explicit rollout/merge readiness. Preserve existing data and
compatibility; schema changes must be incremental and reviewed. No automatic
grant expansion or production compliance claim is authorized.


## Approved industry expansion and application catalog policy (2026-12-26)

Extend the multi-application architecture with industry solutions as commercial
groupings of reusable suites and applications. Industry classification must not
duplicate application identities, data, or authorization logic.

Future industry roadmap: Education (admissions, enrollment, SIS, academics,
grading, school finance, LMS, library and portals); Transportation (fleet,
routes, dispatch, booking, drivers, fuel and maintenance); Automotive Services
(vehicle records, appointments, estimates, job orders, workshop, spare parts,
car wash/detailing, billing and warranty). Reuse shared HRIS, payroll, inventory,
procurement, accounting and collaboration where appropriate. Keep student,
employee, customer and vehicle domain records distinct; support explicitly
authorized campus, department, class, fleet and workshop scopes as needed.

This section supersedes the earlier launcher rule that only authorized released
applications are displayed: owners and authorized business administrators may
browse a catalog of released but unsubscribed applications, shown locked with
features and upgrade requirements. Operational users see only authorized
applications by default. Catalog visibility is not operational authorization.

Application states: released and entitled with effective permission (open);
released but not entitled (locked, upgrade details); missing personal permission
(hidden by default); planned/unreleased (optional coming-soon preview, never
launchable or purchasable as a working application); maintenance (temporarily
unavailable). Backend checks remain mandatory for every protected operation.
Do not reveal tenant data through previews. Upgrade requests require authorized
billing actors, transparent pricing and verified effective subscription changes;
refresh entitlements after activation without automatically expanding personnel
grants. Downgrades preserve records subject to retention policy and restrict
access according to effective entitlements. Define safe handling of in-flight
operations and revocation before rollout.

Platform administration may configure registered application branding, catalog
visibility, suite/industry grouping, display order, plan availability and release
status subject to implementation readiness and dependency checks. Metadata
configuration cannot create working functionality or bypass authorization.

Delivery priority: complete the shared application workspace architecture and
commercial retail/POS first; expand inventory/procurement, HRIS, attendance,
payroll, accounting and industry-specific applications incrementally. Education,
transportation and automotive are roadmap commitments in direction only, not
release dates or implemented functionality. Plan tiers and pricing shown in
design prototypes are illustrative and not approved commercial prices.
