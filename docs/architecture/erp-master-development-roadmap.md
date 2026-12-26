# AESBizNiz ERP — Master Development Roadmap

Approved direction: 2026-12-26. This is a living implementation guide, not a release-date commitment. The [secure workspace architecture](secure-business-workspace.md) governs security and architecture; this roadmap governs sequencing and acceptance. Record deviations explicitly.

## Product strategy

One industry-extensible SaaS ERP, one login, multiple authorized businesses and independently navigable applications. Use a modular Django monolith, shared services and tenant-scoped data. Industry solutions and suites group reusable applications; applications contain submodules and action capabilities. Complete one commercially useful application before expanding. Preserve working retail functionality and existing data; no unnecessary database reset or wholesale rewrite.

## Current baseline

Business-first workspace committed at 0c9e8df; user reported 53 targeted automated tests and 24 manual checks passed. Full CI and unchanged security dependencies are not independently confirmed here. Architecture decisions committed at 08643a5 and 6fc9dd5. Feature activation and production merge remain gated. Local OTP settings and review artifacts must not be committed.

## Immediate milestone ERP-APP-01

| Batch | Deliverable | Acceptance gate |
|---|---|---|
| APP-01A | Inventory existing registry, routes, plans, capabilities; extend stable application metadata | Idempotent registration, unique keys, dependency validation, migration compatibility, default-deny new grants |
| APP-01B | Industry and suite grouping, catalog metadata | One application can belong to multiple suites without duplicate grants or records |
| APP-01C | Business home, launcher, available/locked/coming-soon states | Owners see authorized catalog; operational staff see permitted apps; no tenant data in previews |
| APP-01D | Application context and switcher | Business/branch/warehouse/terminal scope validated; stale tabs and active POS protected |
| APP-01E | Dedicated dashboards and registry-driven navigation | Correct sidebar, direct URL guards, responsive UI, all themes |
| APP-01F | Subscription and capability integration | Verified effective upgrades unlock entitled released apps only; downgrade/revocation restricts access; no automatic personnel grant expansion |
| APP-01G | Integrate existing retail routes and services | POS, catalog, inventory, purchasing and sales regression; no duplicate implementation |
| APP-01H | Security and release-readiness review | Cross-tenant, direct API, export, file access, stale forms, OTP, plan changes, CI and UI acceptance |

Implement in small reviewed batches. Inspect current source before choosing schema or moving folders. A metadata-only application is not a working product.

### APP-01A registry checkpoint

The built-in registry preview and apply paths validate application references before module writes. Run `python manage.py sync_module_registry --applications` to inspect the ordered application definitions without writing data. The existing `--manifest` export retains its modules and setup fields. Custom plugin inventories retain their own module validation.

The 12 definitions describe planned or development workspaces. Grouping modules does not change subscriptions, grants, menus or launch routes. No migration is required. APP-01B adds suite and industry grouping.

The metadata baseline at [7e39060](https://github.com/aestaines/store_management/actions/runs/51903655777) passed all four CI jobs. The integration passed five metadata and four command tests in isolated Django with SQLite and fixture routes. Verify the integration commit separately in project CI before acceptance.

### APP-01B industry and suite grouping

[APP-01A CI](https://github.com/aestaines/store_management/actions/runs/51904802999) passed on 542e3da. The read-only `--applications` JSON now adds `suites` and `industries`. Each suite references application keys. Each industry references suites and lists distinct application keys in registry order. Inventory belongs to both Retail Management and Supply Chain. Adding a suite to an industry never changes a plan, activates an application or grants access.

Edit `apps/core/application_groups.py` to adjust the initial groupings. Built-in synchronization validates both levels before writing. Run `python manage.py test apps.core.test_application_registry apps.core.test_application_sync` to check the contract. Eleven tests passed in isolated SQLite with fixture routes. APP-01C will filter the catalog for the selected business and user before display.

### APP-01C business home pilot

[APP-01B CI](https://github.com/aestaines/store_management/actions/runs/51908803002) passed on 4c4167b. With ERP_BUSINESS_WORKSPACE_ENABLED enabled, business home groups existing module shortcuts under workspace labels. Each shortcut requires an eligible deployment, a ready subscription and a matching filtered sidebar link. Existing views still authorize each request. Standalone application routes remain disabled.

Check the following on desktop and mobile in light and dark themes.

- Select a business as owner. Expand Coming soon and verify that planned products have no launch or purchase links.
- With the Catalog or Inventory pilot enabled and deployed, use an active plan missing the module or a dependency. Verify a locked card and an owner-only Review subscription link. Switching businesses must refresh these results. Billing changes remain separate.
- Select an eligible branch as assigned personnel. Confirm the authorized shortcut opens the correct branch. Clear the branch and verify the shortcut disappears. Personnel should see neither upgrade prompts nor planned products.
- Verify the empty state for personnel without a branch. Check the platform administrator still lands outside business home.

The two retail pilots are the initial scope for plan locks. Administration and collaboration shortcuts reuse existing destinations. APP-01D covers switching workspaces and APP-01F covers the upgrade flow. Disable the workspace flag to restore the existing login destination.

### APP-01G Store Management acceptance

Store Management groups Overview, Catalog and Inventory. The [permission and UI acceptance guide](store-management-acceptance.md) tracks which pages and actions are connected. The inventory pilot introduced in 5f7223d is opt-in. It covers stock movement history, adjustments, transfer and count lists, and expiration reports with a separate export grant. The next inventory increment adds transfer creation and details, count creation, quantity entry, application and cancellation with separate actions. Verify CI and local acceptance before release.

## Product delivery sequence

| Stage | Scope | Dependency / exit criterion |
|---|---|---|
| 0 | Secure shared platform | Authentication, tenant isolation, membership, OTP, recovery, audit, subscriptions, capability and workspace controls validated |
| 1 | ERP-APP-01 | Launcher, catalog, application-specific navigation and scope gates accepted |
| 2 | Commercial Retail/POS | End-to-end sales, payments, returns, terminal shifts, receipts, stock and necessary procurement dependencies; independent regulatory validation |
| 3 | Inventory and Procurement expansion | Catalog, warehouses, movements, transfers, counts, expiry, suppliers, purchasing and receiving |
| 4 | Human Capital | HRIS and recruitment first, then schedules/attendance/leave, then payroll using approved time and compensation; validate local statutory requirements |
| 5 | Finance | Accounting, expenses, receivables/payables, ledger, reporting; controlled postings from retail and payroll |
| 6 | Education | Admissions/enrollment, SIS, academic periods, curriculum, class schedules, grades, school finance, student/parent/faculty portals; evaluate LMS integration versus native implementation |
| 7 | Transportation | Fleet, drivers, routes, schedules, dispatch, ticketing, fuel, maintenance and trip finance |
| 8 | Automotive | Vehicles, appointments, estimates, job orders, workshop, parts, car wash/detailing, invoices and warranty |
| 9 | Further expansion | Commerce, delivery/logistics, collaboration, BI and future industries according to dependencies and commercial priorities |

Stages are priority guidance, not rigid dependencies: minimum inventory and purchasing functionality needed for POS must ship with POS. Existing collaboration features remain supported. Do not start multiple unfinished industry products merely to populate the catalog.

## Subscription and application catalog

Released + entitled + authorized + valid scope: open. Released but unsubscribed: locked with upgrade details for owners/authorized administrators. Missing personal permission: hidden by default. Unreleased: optional coming-soon preview, never purchasable as working functionality. Maintenance: temporarily unavailable. Separate catalog visibility, release readiness, business entitlement and personal capabilities.

Upgrade flow: authorized billing actor selects plan, reviews pricing and effective date, submits payment/approval, verified activation updates entitlements, launcher refreshes, personnel grants remain separately controlled. Downgrade preserves records subject to retention rules; define in-flight operation handling and authorized export/retention access before rollout. Actual plan names, prices, proration and payment automation require separate approval.

## Definition of done per application

- Approved scope, data ownership, dependencies, capability and operational scope matrix.
- Tenant isolation at queries, views, APIs, mutations, exports and files; no platform-admin tenant operational access by default.
- Professional responsive UI, dedicated dashboard/navigation, shared themes and accessible controls.
- Incremental migrations, rollback/recovery plan, idempotent integrations, audit trail.
- Scoped automated tests, security regression, CI and user UI acceptance; no obsolete tests silently removed to hide failures.
- User/admin documentation, setup and demo data, operational support and applicable compliance review.
- Release status only changed after explicit readiness review. No claim of production compliance solely from automated tests.

## Working agreement and change control

Developer inspects source, implements scoped changes, writes tests, reviews CI and documents functionality. Master Alex performs local UI/business acceptance and approves functionality. Routine safe scoped work may proceed without repeated approvals; stop for failures, security/data risks or merge decisions. Use targeted CI for scoped changes and broader DB/security regression for schema/auth/permission changes. Documentation-only changes should not trigger unnecessary application regression when workflow policy permits.

Keep development branch until acceptance and merge readiness. Never commit local OTP settings, credentials, or temporary review artifacts. Maintain this roadmap and architecture document when approved requirements change. Record actual commit, test results, blockers and acceptance evidence per batch; do not mark planned features implemented.
