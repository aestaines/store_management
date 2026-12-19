# Project Guide — architecture and business rules

Primary guide for product goals, architecture and engineering conventions. For current progress and delivery order see [Product Master Roadmap](PRODUCT_MASTER_ROADMAP.md). BusinessEntity is the target tenant boundary; older scope descriptions below describe historical foundations, not sufficient authorization for new staff. Products and master data must be tenant-owned; branch availability is separate. See the roadmap for migration and activation gates.

## Company and product charter


Agreed working identity, 17 December 2026. Founder and CEO: Alexander E. Sta. Ines (preferred address Chief Alex or Master Alex). This is an internal planning designation, not evidence of incorporation, trademark clearance or legal appointment.

- Company: AESBizNiz Technologies.
- Proposed flagship product: AESBizNiz ERP, integrated ERP and business collaboration platform.
- Company tagline: Empowering Business Through Technology.
- Product tagline: One Platform. Connected Business.
- Retain repository, local folder, Django apps, database and Jira technical identifiers as store_management until a separately approved migration/rebranding plan.
- Vision: trusted, accessible, secure and scalable technology empowering businesses.
- Mission: integrate people, processes and technology to simplify operations, improve productivity and support sustainable growth.
- Values: accountability, integrity, security, quality, affordability, innovation and financial sustainability.
- Potential service lines: SaaS/software solutions, implementation, training, support, consulting, integrations, AI and cloud services. Not current commercial commitments.

## Governance and funding

CEO approves major business rules, security/architecture policy, legal and regulatory decisions, material UX changes, destructive operations and financial commitments. Routine engineering, tests, documentation and verified noncritical merges may proceed under existing authorization. No cloud purchases now; use existing local resources, scale from client revenue and validated demand. Maintain explicit go signal for consolidated local updates.

## Commercial readiness checklist

- [ ] Verify name, trademark (IPOPHL/WIPO), DTI or SEC and domain availability.
- [ ] Choose sole proprietorship or OPC with qualified advice; do not use Inc., Corp. or OPC before applicable registration.
- [ ] Register business, BIR and applicable permits; establish banking and accounting.
- [ ] Validate pricing, costs, contracts, privacy, IP, support, retention and SLA.
- [ ] Finalize logo, brand assets and configurable product branding; do not rename technical identifiers prematurely.
- [ ] Reconcile GitHub enhancement backlog and Jira; assign unique IDs, dependencies, acceptance criteria and evidence.
- [ ] Review product roadmap at each milestone and document scope changes.

## Additional candidate expansion register

Evaluate, do not promise: recruitment, onboarding/offboarding, performance, training, benefits, HR documents; procurement RFQ, supplier performance, landed cost; CRM credit/collections, feedback and consent-based marketing; calendars, task/project management, knowledge base, asset maintenance and help desk; mobile applications, AI assistant with tenant-safe retrieval, demand forecasting, OCR and anomaly detection. All require individual specifications, privacy/security review, cost and priority assessment.

See [Product Master Roadmap](PRODUCT_MASTER_ROADMAP.md) for delivery checklist, infrastructure and subscription proposal. ENH-322 and tenant isolation remain the immediate priority.

## Approved enterprise core and plugin architecture (19 December 2026)

Decision: evolve AESBizNiz ERP into a multi-tenant, subscription-based, plugin-extensible enterprise platform. Retail remains the first product delivery. This section supersedes conflicting historical architecture and sequencing guidance; it is an approved target, not implemented functionality or a security certification. Keep the existing Django modular monolith and technical identifiers; no infrastructure purchases or rewrite.

### Identity, organization and responsibilities

- One global human login, separate authorized business relationships. BusinessEntity remains the tenant boundary. Preserve existing owner/admin and staff memberships and branch assignments during incremental migration. Future multi-business staff membership requires explicit invitation/acceptance and independent tenant context; do not relax today's single-business staff guard until verified. Never silently attach existing identities.
- Platform administration is distinct from tenant administration. Owner authority and ownership transfer remain protected. Future customer, supplier, contractor, auditor and partner relationships use scoped portal access; service accounts and device identities use dedicated credentials.
- Flexible business-owned OrganizationUnit tree (division, department, section, team), optional levels, same-tenant parent and cycle validation. Physical branch/site, warehouse and terminal remain separate from organizational units. Future business groups/regions must not merge tenant boundaries.
- JobPosition describes employment, not authorization. Position assignments and reporting relationships may have history; neither grants access automatically. Business-specific job titles may be numerous; avoid hardcoding every title as a security role.
- BusinessRole is a configurable bundle of registered permissions. Provide protected system templates and business-owned custom roles; multiple active assignments per staff member, explicit business/branch scope, optional future organizational and time-bound scope. Primary branch remains the default POS context, not a universal authorization grant.
- Central resolver: active identity/membership, module release and entitlement, resource tenant/branch scope, active role grants, scoped individual overrides (deny wins), mandatory transaction/relationship rules. No self-elevation or delegation beyond grant authority. No global role fallback. New capabilities denied by default; no automatic permission escalation on title changes or module installation. Separation of duties includes preventing prohibited self-approval and own-payment verification. Preserve and reconcile legacy role defaults/overrides before cutover.
- Future temporary, scheduled and delegated responsibilities require effective dates, revocation, audit and bounded authority. Design extension points now; implement with concrete workflows.

### Module, permission, entitlement and navigation registries

- A plugin is a deployable package; a module is a business capability. One plugin may provide several modules. Use stable namespaced identifiers and code-controlled definitions for routes, permissions, dependencies, compatibility and mandatory security rules. Registry synchronization is explicit, validated and idempotent; preserve administrator-managed labels, order, visibility and plan assignments. Unknown or unavailable capabilities fail closed.
- SubscriptionPlan, versioned plan-module relationships, BusinessSubscription and effective BusinessModuleEntitlement are proposed concepts. Entitlement is independent of individual permissions. Support optional add-ons and controlled trials later. Preserve data on downgrade, expiry or disable; define retention/export/read-only and in-flight transaction policies before enforcement. Existing businesses need an explicit compatibility entitlement migration; no accidental lockout or unrestricted fallback. Commercial names, prices and limits remain unfinalized.
- Database-driven Workspace, NavigationGroup and NavigationItem configuration references registered modules/routes. Platform administrator may arrange labels, icons, visibility, grouping and sibling display_order (default 10,20,30; stable tie-breaker), preview and publish. Validate references and prevent cycles; protect recovery/admin routes. Do not allow arbitrary executable routes or editable mandatory authorization checks.
- Workspace selector, collapsible groups, shallow menu hierarchy, active page/breadcrumb, compact sidebar, mobile off-canvas, search and remembered preferences. Consolidate related screens into tabs where appropriate. Hide empty groups and unauthorized/unentitled items. Favorites/recent pages are optional later. Separate platform and business administration. Navigation visibility is not authorization; hiding a link does not revoke backend access.
- Use one authorization policy for navigation, views, APIs, reports, exports, files and jobs. Cache only context-scoped navigation, invalidate on configuration/role/entitlement changes, and recheck sensitive operations server-side. Never share tenant-specific cache entries.

### Plugin contract and core schema ownership

- First-party Django apps remain in this repository initially. Adopt declarative manifest metadata (stable package ID, publisher, version, type, core/SDK compatibility, dependencies, provided modules and registration entry points), app-owned models/migrations, namespaced URLs/templates/static assets, services, tests and docs. Exact manifest schema and SDK API require source review before implementation.
- Plugins own their tables, indexes and migrations; no independent ALTER/DROP or migration of core or other plugin tables. Approved references to core identities/tenants are allowed with safe deletion semantics and tenant validation. Extend employee data via plugin-owned tables rather than adding payroll/attendance fields to User. Core changes require separately reviewed core migrations. Registration and audit writes via approved core services are allowed.
- Shared extension contracts: module/permission/navigation registration, scoped service APIs, events, settings, reports, widgets, scheduled tasks, notifications and integrations. Keep mandatory stock/financial invariants synchronous and transactional where needed; optional asynchronous subscribers use durable outbox, retries, idempotency and tenant checks when implemented. Avoid circular dependencies.
- Trusted in-process Python is not sandboxed. First-party and reviewed partner packages require controlled CI/deployment, dependency and migration checks, code review and security tests. No arbitrary executable ZIP upload or runtime installation by tenant admins. Untrusted extensions must run externally with restricted APIs and credentials. Database ownership policy alone is not a security sandbox.
- Separate deployment/installation, registry synchronization, publication, tenant entitlement and personnel authorization. New Django code/migrations normally require controlled deployment/restart; enabling an installed module or changing navigation does not. Lifecycle: planned/development/testing/beta/released/maintenance/deprecated/retired; protected core cannot be casually disabled. Disable preserves data; uninstall requires dependency, retention, backup/recovery and explicit destructive-operation review.
- Future plugin manager displays version, publisher, compatibility, dependencies, release/health status and installation history. Start with registry/configuration management, not a marketplace or package installer. Later independent packaging and SDK; public marketplace only after isolation and governance are ready.

### Expansion portfolio (candidate capabilities, not delivery commitments)

Retail/commerce (POS, catalog, pricing, promotions, online/bulk ordering, loyalty, gift cards, marketplace); supply chain (procurement, suppliers, warehouse, demand/replenishment, logistics, delivery, fleet, traceability/recall); workforce (HRIS, recruitment, attendance, scheduling, leave, payroll, benefits, training/LMS, performance); finance (GL, AP/AR, cash/bank, budgets, tax, fixed assets, costing); CRM (leads, pipeline, quotations, service/help desk, marketing, customer portal); manufacturing (BOM/recipes, MRP, work orders, quality, waste); assets/facilities/maintenance; projects/tasks/workflows/approvals; collaboration (chat, social feed, documents, knowledge, calendar); governance/privacy/risk/compliance; BI, forecasting and tenant-safe AI. External payment, banking, courier, accounting, hardware, storage and AI providers are integration candidates, not partnerships. Prefer configuration and approved extensions over client-specific core forks.

### Acceptance and governance

Before operational access expansion: audit actual models, migrations, permissions, routes and sidebar; document compatibility mapping; test fresh and populated DB migration, existing onboarding/imports/activation, role/override preservation, cross-tenant/branch denial, entitlement and direct URL/API parity, revoked access, registry resync, ordering and empty groups. No operational route is enabled solely by registry or menu changes. Retain restricted staff middleware until each module is verified. Reference Time & Attendance as the first new plugin after core and retail isolation gates; validate extension without plugin-owned core schema alterations. Update FAQ, user/developer docs and Jira evidence as features ship. See the Product Master Roadmap for implementation order.

### EF-A source review and compatibility register (19 December 2026)

Reviewed source baseline 07d90aa (PR 77 documentation merge). This is a static dependency review, not exhaustive endpoint testing or a production security audit. No operational access changes authorized by this review.

| Existing component | Compatibility decision |
|---|---|
| User, sessions, photos, appearance, invitations, import history | Retain; preserve identity and existing account lifecycle during additive migration. |
| BusinessEntity and owner/admin memberships | Retain tenant boundary and protected ownership authority; integrate delegated grants without broadening them. |
| Staff membership role choices, staff_onboarding, staff_readiness, personnel import | Retain legacy role field initially; map each existing role to protected template, compare configured permissions including overrides, then migrate forms/imports and readiness checks. Never grant new capabilities implicitly. |
| UserStoreAssignment and User.store | Preserve explicit assignments and current primary POS branch; future per-membership primary context requires separate migration and lifecycle redesign. |
| personnel_lifecycle and restricted middleware | Global user suspension and exactly-one staff membership are current assumptions; do not enable multi-business staff until membership-specific suspension, invitations, session revocation and context isolation are tested. |
| staff_permissions and personnel_operational_access | Configuration and explicit branch check are useful foundations, not complete authorization; preserve deny precedence and delegated grant limits. |
| core/navigation, context, base template | Retain centralized rendering and active-route behavior; migrate code-controlled routes to database presentation configuration with protected recovery links. |
| core/decorators and core/scope | Legacy global permission and primary-store mechanisms remain; migrate callers individually, no blanket fallback or global group grants. |

Operational view dependency inventory (main views.py files inspected): catalog uses global decorators; customers/suppliers use legacy scope for related history; expenses, purchases and sales use scope_store; dashboard and promotions use scoped_store_id; inventory already imports tenant_stores/tenant_warehouses but still uses global decorators; reports and audit logs use global permission decorators; stores mixes global decorators and business-specific administration. Inspect individual endpoints, forms, services, exports, background tasks and resource queries before each cutover. Deferred purchase PR 66 remains separate. Existing test inventory includes staff lifecycle, invitations, import, role overrides, tenant/store access, personnel navigation, inventory movement scope and administrator permissions; presence of tests does not prove full coverage.

Migration policy: additive organization tables first, no changes to existing role choices or staff access. Rehearse fresh and populated MySQL/MariaDB databases, backup and recovery, compare legacy and proposed decisions per tenant/branch, preserve denied and unknown permissions, then controlled per-module cutover. No destructive cleanup until acceptance. EF-A remains open for endpoint-level coverage, exact permission mapping, migration rehearsal and Jira reconciliation.

### Permanent architectural impact review

Every enhancement must assess tenant/data ownership, identity and lifecycle, core/plugin schema boundaries, permissions and grant authority, entitlements, navigation, dependencies and compatibility, privacy, transaction integrity, migrations/recovery, tests and documentation. Record material decisions and unresolved risks before release. Design extension points for localization (language/currency/time zone), background jobs, storage abstraction, notifications, workflows, document numbering, retention, versioned APIs, monitoring, backup/recovery, feature flags and tenant preferences. Implement only when justified; these are future capabilities, not new immediate delivery commitments. Preserve the approved EF sequence and two canonical master documents.

## Engineering architecture baseline (16 December 2026)


> Reviewed against the GitHub master branch on 16 December 2026.
>
> This is the working engineering guide for future enhancements. It records architecture visible in source, established business rules, known gaps, and a safe development order. It is not a full line-by-line audit, production security certification, or proof of regulatory compliance.

## 1. Product direction

Build a commercially usable Philippine retail store-management and POS system for single-store and multi-branch operators. Strengthen the existing system in small, tested increments; do not rewrite working modules merely to make the architecture look uniform.

Core workflow: configure taxpayer/business identity, stores/branches, warehouses, terminals and staff; maintain products and pricing; purchase and receive stock; manage inventory; sell through POS; handle returns and expenses; reconcile cash/payment activity; and produce operational and financial reports with traceable audit history.

## 2. Technology and application map

- Backend: Django 5.2 and custom Django authentication model.
- Database: MySQL/MariaDB is the primary target; SQLite is used for selected local test runs.
- UI: server-rendered Django templates, Bootstrap 5 and JavaScript enhancements.
- Reporting/export: CSV, XLSX (openpyxl) and PDF (ReportLab) in relevant modules.
- Runtime: environment-based configuration; default timezone Asia/Manila.

| App | Responsibility and current foundation | Enhancement direction |
|---|---|---|
| core | Shared CRUD, scope, tables, forms, exports, utilities and context | Consolidate stable conventions; audit query and permission boundaries. |
| accounts | Custom User, Groups-based roles, permissions, login history and tracked sessions | Review role matrix, account lifecycle, password/session controls and store assignment. |
| stores | BusinessEntity, Store, Warehouse, POSTerminal and session-bound terminal leases | Complete taxpayer registration and branch/terminal configuration; test lease recovery and ownership edge cases. |
| audit_logs | Central audit record service | Verify coverage of all critical mutations, retention, filtering and export. |
| catalog | Categories, subcategories, brands, units, conversions, products, variants and barcodes | Finish product/variant workflows, imports, supplier catalogue integration and data quality. |
| promotions | Product/store/date-scoped promotions and best-promotion selection | Verify conflict rules, reports, audit and discount interactions. Promotions do not stack; POS selection is retail-only. |
| inventory | Stock levels, movement ledger, batches, reservations, transfers/counts and valuation selectors | Verify adjustment/transfer/count workflows, expiry monitoring, valuation and concurrency on MySQL. |
| suppliers | Supplier contacts, terms, TIN and supplier-product catalogue | Improve purchase history, balances and vendor-specific product data. |
| purchases | Purchase orders, goods receipts, payments and returns | Strengthen receiving variance, partial deliveries, payable aging and reconciliation. |
| customers | Customer profiles, statutory eligibility flags and loyalty balance | Implement compliant statutory discounts and a ledger-based loyalty design; improve privacy. |
| sales | POS, sales, payments, payment proofs, holds and customer returns | Official invoice lifecycle, statutory discounts, immutable issuance, X/Z readings and cash accountability. |
| expenses | Store-scoped expenses, categories and receipt validation | Approval controls, recurring expenses, reports and export completeness. |
| reports | Permission-aware report registry and CSV/XLSX export | Reconcile reports to source ledgers; improve branch comparisons and coverage. |
| dashboard | Permission-aware sales/inventory summaries and charts | Validate KPI definitions, query efficiency and role-specific exposure. |

## 3. Core domain boundaries and invariants

### Business identity and store scope
- BusinessEntity is the registered taxpayer/legal business identity.
- Store is a store/branch/registered business location; Warehouse is a stock location; POSTerminal is a POS machine/register.
- A taxpayer may operate multiple stores. Do not create a separate taxpayer for each branch unless the customer's legal registration requires it.
- User.store, scoped_store_id(), scope_store() and permission checks define employee visibility. Super Administrator and authorized Store Owner cross-store access must remain deliberate and tested.
- Store-level settings must not leak across stores.

### Product, inventory and purchasing
- Product is the catalogue identity; ProductVariant is the sellable SKU.
- Stock is stored in the product base unit; purchase and selling units require explicit conversion rules.
- Cost precision is four decimal places; money is two decimal places; quantities use three decimal places where applicable.
- Every stock change must go through the inventory service and create a matching movement ledger entry.
- Batch/expiry allocation excludes expired stock from sales and uses earliest-expiry-first allocation. Held sales reserve stock.
- Purchasing follows draft/approval/receiving; stock increases when goods are received. Moving-average cost is updated on receipt.

### Sales and checkout
- Server-side services are authoritative for prices, discounts, taxes, stock and payment totals; browser calculations are previews only.
- Preserve checkout idempotency, held-sale reservations, split-payment reconciliation, retail/wholesale pricing and return allocations.
- Promotion, manual discount and BNPC selection must retain the current non-stacking and permission rules.
- Customer statutory eligibility flags do not mean statutory discount calculations are complete. Current checkout line preparation initializes SC/PWD discount amounts to zero; ENH-286 is critical.
- Product tax classification must be vat, zero or exempt. A recent guard rejects invalid values and receipt reporting flags legacy unclassified lines; the complete tax reconciliation review remains open.

### POS terminal lease
- A lease belongs to the authenticated user and exact Django browser session, not merely the username.
- Heartbeat, expiry, release and server-side checkout guards are security boundaries.
- Terminal lease, cashier shift and business-day closing are separate concepts.

### Audit and privacy
- Important mutations should record actor, action, target, timestamp and useful before/after values.
- Payment proofs must remain in private storage and be served only through permission-checked views.
- Minimize customer and statutory identifiers. Do not expose cost price, financial metrics or cross-store records without permission.

## 4. Current foundations and verification state

### Invoice workstream progress — 15 December 2026

- ENH-282 seller identity and branch registration foundation is implemented; the user reported 47 tests passed in 13.902 seconds. The exact command was not included in the result message. See `docs/ENH-282_SELLER_IDENTITY_VERIFICATION.md`.
- ENH-283 is In Progress. Step 1 now persists the issuing terminal on `Sale` through a nullable protected FK and revalidates terminal activity plus the cashier/session-bound lease under row locks inside the checkout transaction. The user reported `python manage.py test apps.sales`: 141 tests passed in 108.409s; Django system check reported no issues.
- The official invoice serial, configuration UI, audited verification/activation services, concurrency-safe activation, immutable issuance snapshot and reprint controls remain outstanding. Step 2 logical schema/lifecycle is agreed. The first model slice is pushed but not yet user-tested: `RegulatoryApproval` and `InvoiceSeries` models, scope/range constraints, model validation, dedicated permissions, migrations and focused tests are present. `Sale.number` remains the internal reference.
- Final official serial identity and legal issuance boundary still require taxpayer-specific authorization and CPA/BIR validation. ENH-315 remains In Progress as the required configuration dependency.
- Detailed findings, invariants, transaction/concurrency requirements, proposed data responsibilities and implementation phases are in `docs/ENH-283_INVOICE_NUMBERING_AND_SERIES_DESIGN.md`.

- Product List has a dedicated template, server-side filters/sorting, bulk archive/restore, exports and product-cleanup safeguards.
- Catalog supports variants, multiple barcodes, unit conversion, product tax type, expiry/batch tracking and discount-eligibility flags.
- Inventory has stock levels, movement ledger, reservations, batches, transfer/count models and stock-adjustment services. Some expiry-monitoring code appears disabled/commented; verify live routes before marking the feature complete.
- Purchasing has purchase-order approval, partial/full receipt, supplier payments and returns; stock changes on receiving.
- POS includes barcode/SKU lookup, targeted search, held sales, split payments, promotions, BNPC/manual discount comparison, receipt printing, returns, idempotency and terminal controls.
- Digital payment proof uses private storage and a separate verification workflow. Upload success is not proof approval.
- Reports use permission checks; audit logging is centralized, but coverage requires action-by-action review.

## 5. Material gaps and risks

### Critical
1. Philippine invoice/BIR obligations: confirm software/taxpayer classification, applicable registration/accreditation/authorization, invoice requirements and e-invoicing scope with a Philippine CPA/tax specialist and BIR.
2. Invoice identity and issuance: seller identity, branch code, official invoice number/series, taxpayer approvals, machine identifiers and issuance timestamp need controlled configuration and transaction-time snapshots. Internal Sale.number is not an official invoice serial.
3. VAT reconciliation: complete mixed VATable/zero-rated/exempt calculations, rounding, discounts and receipt reconciliation. Never hide an unclassified amount.
4. SC/PWD and BNPC statutory workflows: validate eligibility evidence, discount allocation, VAT treatment, limits and invoice annotations. SC/PWD computation is incomplete.
5. Returns, voids and adjustments: preserve original issued documents and link every return/refund/credit/debit adjustment to the original sale/invoice.
6. Cashier accountability: X/Z readings, shift opening/handover, cash-in/out and expected-vs-counted cash are not yet a complete subsystem.
7. MySQL concurrency: test locking, unique constraints, rollback and race conditions for stock, checkout, terminal leases, invoice numbering and day closing.

### High
- Verify stock adjustments, transfers, physical counts, expiry monitoring and valuation under multi-warehouse data.
- Complete supplier purchase history/catalogue, payables and receiving variance workflows.
- Improve expense approval and financial-report reconciliation.
- Verify audit coverage for product, stock, purchasing, sales, payments, returns, settings, users and permissions.
- Complete desktop/mobile/tablet regression and production settings, backups, logging, HTTPS and private-file deployment checks.

### Future
- Offline-first POS and synchronization.
- Customer self-service portal, privacy/consent workflows and ledger-based loyalty/member cards.
- Local print agent/direct thermal printing for hosted deployments.
- Global search, saved filters and richer operational notifications.

## 6. Receipt and invoice architecture decisions

The Alfamart receipt in screenshots is a visual/structural reference only. Do not copy another retailer's identity, regulatory values or customer policy.

Keep three data scopes distinct:
1. Taxpayer identity (registered name, business name, TIN, tax status and registered address) belongs to BusinessEntity.
2. Branch identity (branch code and location) belongs to Store. Machine identification number, machine serial number and software license belong to POSTerminal.
3. Regulatory approvals and invoice series belong in dedicated scope-aware records. Actual approval may be taxpayer-wide, branch-specific or terminal-specific; do not duplicate taxpayer-level approvals across branches.

Future configuration should represent, only where applicable and supported by actual documents: approval type (for example PTU or ACCN), reference number, issue date, approved invoice series/range, next controlled number, MIN, machine/software identifiers and supporting document reference. Do not assume every field applies to every deployment. Never invent TIN, branch code, MIN, PTU, ACCN, series or dates. Do not add generic validity periods or obsolete five-year validity wording without a current applicable rule.

A completed sale should eventually retain an immutable invoice issuance snapshot: official serial, seller/buyer details as issued, lines and amounts, tax/discount breakdown, applicable machine/approval identifiers and issuance timestamp. Reprinting must be marked as a reprint and must not allocate a new serial.

Receipt content should include applicable seller identity, invoice type/serial, date/time, cashier/terminal, item quantity/description/unit price/line amount, discounts, VATable/VAT-exempt/zero-rated breakdown, total, payment methods, amount tendered and change. Collect buyer registered details only when applicable.

The receipt bottom should distinguish customer exchange/return policy (store-authored, configurable text), thank-you/footer message, and regulatory machine/software/approval/series details. Customer policy is not a BIR approval. Do not copy Alfamart wording or hard-code legal terms; validate the store policy and applicable consumer rules. Keep the 80 mm view readable and consider a full-page invoice view if required.

## 7. Cashier readings and day closing — agreed rules

- X-Reading is a non-blocking, non-resetting snapshot of completed transactions. It must not close POS. Exclude incomplete/in-progress checkouts and use a consistent transaction boundary.
- Z-Reading is a controlled end-of-business-day close for the relevant terminal or sales-operation scope. Stop new checkouts for that scope, allow active checkouts to finish or be safely resolved, then persist the close. Reprints must not advance the Z-counter.
- Do not conflate terminal lease, cashier shift and Z-reading close.
- Define authorized corrections/reopening, late returns and post-close adjustments with immutable records and audit history before implementation.

## 8. Physical card terminal integration — planned

The POS currently records payment methods; it does not process bank-card transactions through a physical terminal. A future ECR (Electronic Cash Register) integration should remove the need for cashiers to re-enter the amount and manually confirm an unverified card payment.

Agreed direction:

- Keep the integration provider-independent, with a separate adapter for each confirmed provider/terminal protocol.
- Investigate Maya Terminal first; consider BDO, BPI and other providers only after confirming support for the exact terminal model and obtaining current vendor integration documentation.
- POS sends the exact amount and a unique payment-attempt reference to the terminal; only a verified provider approval can satisfy the card payment.
- Treat decline, cancellation, timeout and unknown status distinctly. Never blindly retry an uncertain charge; query/reconcile the original attempt first.
- Preserve split payments, checkout idempotency, sale/stock transaction boundaries, store/branch scoping and audit history.
- Keep card credentials on the certified terminal/provider. Do not store full PAN, CVV/CVC, PIN or track data in the POS.
- Distinguish the physical payment terminal from the existing POS terminal lease/register session.
- Confirm provider support for refunds, voids, status inquiries, settlement reports, sandbox, certification, security and commercial terms before implementation.

Preliminary effort for one provider and confirmed terminal model is 15–24 working days of engineering, excluding merchant onboarding, hardware procurement, provider certification/UAT and external dependencies. This estimate must be revisited after vendor discovery.

See [POS Card Terminal / ECR Integration Plan](POS_CARD_TERMINAL_ECR_INTEGRATION.md) for the full cashier workflow, architecture, states, failure handling, vendor checklist, security requirements, acceptance criteria and delivery phases. Tracked as ENH-319 in the enhancement backlog.

## 9. Recommended development sequence

| Phase | Focus | Exit condition |
|---|---|---|
| 0 | Baseline tests | Record exact check/test commands and MySQL/MariaDB results. |
| 1 | Finish payment-proof verification and receipt safeguards | ENH-311 verified; invalid-tax guard and unclassified receipt warning tested; receipt screenshots reconciled. |
| 2 | Finalize invoice requirements and configuration design | ENH-282 seller identity foundation is implemented and user-tested (47 tests reported). ENH-283/ENH-315 design is in progress; CPA/BIR validation must resolve taxpayer category, approval scope, document type, series and buyer data before production issuance. |
| 3 | Invoice issuance foundation | Step 1 complete: persist issuing terminal and transactionally revalidate its lease (141 `apps.sales` tests passed per user report). Next define and implement scope-aware approval/series configuration, then unique serial allocation, immutable snapshot and reprint controls. Follow `docs/ENH-283_INVOICE_NUMBERING_AND_SERIES_DESIGN.md`. |
| 4 | Statutory discounts and tax | SC/PWD/BNPC rules and mixed tax treatment have dedicated regression coverage. |
| 5 | Adjustments, returns and readings | Original-invoice linkage, X/Z readings and cashier cash accountability. |
| 6 | Inventory and purchasing QA | Receiving, batches, FEFO, adjustments, transfers, counts, expiry and supplier balances verified. |
| 7 | Reports and audit | Reports reconcile to source ledgers; permissions, audit coverage and exports verified. |
| 8 | Cross-device and release readiness | Device QA, MySQL concurrency, backups, deployment/security checklist and operator documentation. |
| 9 | Future capabilities | Offline-first, customer portal/loyalty and direct printing after core stability. |

## 10. Required implementation workflow

1. Inspect current GitHub master code and related tests before editing.
2. State business rules and acceptance criteria before code changes.
3. Make the smallest coherent change; avoid unrelated refactoring.
4. Add tests for success, invalid input, permissions, cross-store access, rollback, concurrency and edge cases.
5. Run Django checks and targeted tests; run the full suite for shared/high-risk changes.
6. User verifies UI/workflow on desktop and mobile where applicable.
7. Update backlog only after verification; include exact command, result, commit and caveats.
8. Keep this roadmap and module-specific guides synchronized.

## 11. Release gate

Do not describe the product as production-ready, BIR-approved/accredited or BIR-compliant until applicable approvals, invoice requirements, accountant review, deployment controls, backups, security checks and full regression evidence are complete.

## 12. Invoice-series administration milestone — 15 December 2026

The ENH-283 configuration UI now includes Regulatory Approvals and Invoice Series administration. The Invoice Series UI supports draft configuration, activation/suspension/closure, linked replacement drafts, branch-scoped access, audit-backed service actions, and range-usage indicators. The official invoice allocator, immutable issuance snapshot, legal serial identity and production BIR validation remain out of scope until taxpayer-specific authorization and CPA/BIR review are complete. The focused Invoice Series UI tests are awaiting local execution.


## 13. Registration evidence and operational permits — agreed design

This workstream is tracked as ENH-320 and ENH-321 in `ENHANCEMENT_BACKLOG.md`. Implement registration evidence first, then build operational permit/license management as a separate capability.

### 13.1 Registration identity and evidence (ENH-320)

Keep legal/taxpayer identity and branch identity in their existing domain records:

- **BusinessEntity** represents the registered taxpayer/business identity.
- **Store** represents the store or branch and its branch-specific registration details.
- Keep the existing registration document reference/number as a searchable text value. An uploaded file is supporting evidence and must not replace that reference.
- Allow an optional supporting document for each BusinessEntity and Store/Branch. The absence of an attachment must not block saving or verification when the existing required registration data is complete.
- Provide a clear paperclip/view action in the Settings listing only when an attachment exists. Place the view action before Edit; do not show a non-functional attachment action for records without a file.
- Store documents privately outside public media storage. Serve them only through authenticated, permission-checked views. Enforce the existing global/store access rules and prevent cross-store disclosure.
- Validate allowed file formats and maximum size. Use safe filenames/storage names and avoid trusting the uploaded content type alone.
- Audit uploads, replacements and removals. A replacement of supporting evidence must not silently reset, grant or revoke registration verification; verification remains an explicit workflow.
- Add focused tests for file validation, private access, role permissions, cross-store boundaries, replacement/removal and audit events.

### 13.2 Operational permits and licenses (ENH-321)

Operational permits are not the same thing as taxpayer or branch registration identity. Manage them as separate records, normally associated with a Store/Branch, allowing multiple permit types per branch.

A permit/license record should support, where applicable:

- Permit/license type and name.
- Issuing authority.
- Permit/reference number.
- Issue date, valid-from date and valid-until/expiry date.
- Optional private supporting document.
- Status and renewal history, including prior permit periods and evidence.
- Expiry monitoring with clearly distinguishable expired, due-soon, valid and non-expiring/not-applicable states as appropriate to the permit type.

Do not assume every registration document has an expiry date. For example, a BIR Certificate of Registration is not generally renewed on a three-year cycle solely because time has passed, while a local Mayor's/Business Permit is generally renewed annually. Other permits have their own rules; capture dates from the actual document and applicable issuing authority rather than applying one global expiry rule.

An expired operational permit should flag the permit for attention and renewal. It must not automatically deactivate the Store/Branch, delete the permit, or change the independent taxpayer/branch registration-verification status. Any operational restriction based on a particular permit must be an explicit, separately approved business rule with an audit trail.

### 13.3 Implementation order and safeguards

1. Complete ENH-320: private attachment storage, optional upload fields, authenticated document viewing, Settings listing actions, audit logging and tests.
2. User verifies the migration, upload/view/replacement flows, permissions, cross-store behavior and targeted tests.
3. Design and implement ENH-321 as a separate permit/license domain model and workflow, including renewal history and scheduled expiry monitoring.
4. Keep registration verification, permit validity and Store/Branch operational status independent. Never infer one from another.

The permit examples above describe common Philippine practice, not a complete legal inventory. Confirm the requirements and validity period for each actual permit with its issuing authority or a qualified local compliance professional.


## 14. Explicit user store access and multi-store operations — ENH-322

### 14.1 Problem and objective

Legacy modules still use `User.store`, `scoped_store_id()` and `scope_store()`. Missing assignments and settings permissions can broaden legacy queries. Review each module before relying on tenant isolation.

ENH-322 separates business administration from branch operations. The owner can delegate daily management to a Business Administrator while retaining ownership. A Store Manager remains branch-scoped. See [administrator setup and responsibilities](enh-322-administration-refinements.md#appointing-a-business-administrator-today) for the current appointment flow, reserved actions and planned invitation workflow. Apply the branch rules below to operational tasks, including POS duty.

### 14.2 Approved business rules

1. **Explicit assignments:** A user may be assigned to one or more active stores/branches. A single-store assignment remains a simple and supported case.
2. **Primary POS store:** A user who is allowed to operate POS must have exactly one primary/default POS store, and that store must be among the user's active assignments. This requirement also applies to managers and administrators when they use POS.
3. **POS location:** POS opens at the user's primary store and uses an active warehouse belonging to that store. Ordinary cashiers cannot freely switch their operating store from within POS.
4. **Terminal binding:** The POS terminal/register used for a session must be registered to the same store as the user's primary POS store. A mismatch must block access with a clear explanation; client-side selection is not authorization.
5. **Manager-controlled duty allocation:** An authorized manager or administrator changes a user's store assignments or primary POS store before the user begins duty (for example, a reliever assignment). The initial implementation may use manual assignment changes; scheduled assignments can be considered separately.
6. **Operational store selection:** Inventory, purchasing and other store-aware operational modules may let a user choose among explicitly assigned stores when the user's permissions allow the requested action.
7. **Warehouse dependency:** Warehouse/location choices must be limited to active warehouses belonging to the selected authorized store. A warehouse ID submitted directly or tampered into a request must be rejected if it does not belong to that store or is not accessible to the user.
8. **Transfers:** A stock transfer requires authorization for both the source and destination stores/warehouses. Access to only one side is insufficient.
9. **Permissions remain separate:** Store assignment answers *where* a user may operate; Django permissions/roles answer *what* the user may do there. Assignment must not grant module permissions, and a module permission must not grant access to every store.
10. **No implicit global access:** A missing store assignment must never mean unrestricted access. Cross-store access for Super Administrators and appropriately authorized Store Owners may remain deliberate and permission-controlled; it must not arise merely because a user has no store or has `manage_settings`.
11. **Historical integrity:** Changing assignments or the primary POS store must not rewrite or relocate existing sales, held transactions, stock movements, transfers, purchases, returns or other historical records. Each transaction retains its actual operating store.
12. **Auditability:** Assignment additions/removals and primary-store changes must record the actor, affected user, before/after store assignments and primary store, timestamp, and useful reason/context where available.

### 14.3 Shared access architecture

Create or refine a single shared store-access service/API rather than duplicating slightly different checks across modules. Its responsibilities should include:

- Return the stores explicitly accessible to a user for the relevant operation.
- Check whether a user may access a particular store.
- Return warehouses accessible to a user, optionally constrained to a selected authorized store.
- Resolve and validate the user's primary POS store.
- Validate that a selected warehouse belongs to the selected store and is within the user's access.
- Validate both endpoints of cross-store workflows such as transfers.

Names and exact interfaces (for example, `accessible_stores(user)`, `can_access_store(user, store)`, and `accessible_warehouses(user, store=None)`) are illustrative. Inspect existing selectors and service conventions before choosing the final API. Replace unsafe implicit fallbacks centrally, then migrate consumers module by module. Do not rely on hidden dropdown options as the security boundary; validate every relevant GET/POST identifier and service call on the server.

### 14.4 Implementation sequence

Consolidate the sidebar under **Business Users** with Directory, Administrators and Personnel views. Preserve existing detail URLs and permission checks. Next, integrate account selection and invitations into the business role workflow. Reuse the membership services and keep one primary owner per business. Multiple delegates can be appointed independently.

1. **Repository inspection:** Review the current User and Store models, role/permission setup, account create/edit forms and views, current scope helpers, store/warehouse selectors, POS location resolution, terminal ownership/binding, and all consumers of `scope_store()`. Map the existing tests before changing behavior.
2. **Assignment and primary-store data model:** Implement explicit user-to-store assignments and a primary-store invariant with a careful migration/backfill from existing `User.store` values. Preserve compatibility where needed during rollout; do not discard existing assignments.
3. **Account administration UI:** Allow authorized administrators/managers to add or remove store assignments and designate one primary POS store where applicable. Prevent selecting an unassigned or inactive primary store. Audit changes.
4. **Shared access service:** Implement the central store/warehouse access API and safe behavior for users with no assignments. Keep role permissions independent of store scope.
5. **POS enforcement:** Resolve POS only from the primary store, require an eligible active warehouse, and verify terminal/store matching. Do not add a cashier-controlled store switch.
6. **Operational modules:** Update inventory, purchasing, transfers, sales/returns, expenses, suppliers/customers where store-scoped, reports, dashboard, audit views and other consumers based on the access matrix. For transfers, validate both endpoints.
7. **Regression and data-integrity verification:** Test migration/backfill, existing single-store users, multi-store users, inactive/unassigned stores, elevated roles, unauthorized IDs, cross-store boundaries, audit events and immutable historical ownership.
8. **User verification:** After automated checks pass, provide a clear pull/test signal for local migration and targeted/full tests, followed by guided desktop/mobile UI and workflow checks. Mark the backlog complete only after both code/test verification and the required user workflow checks.

### 14.5 Minimum acceptance tests

- A single-store user sees and operates only the assigned store.
- A multi-store user can select only assigned stores in authorized operational modules.
- A POS-enabled user without a valid primary store cannot enter POS.
- The primary POS store must be an active assignment; changing/removing that assignment must enforce the invariant.
- Cashiers cannot switch POS store by changing browser parameters or submitting a forged request.
- A terminal registered to a different store than the user's primary POS store is rejected.
- A warehouse from another store or an unassigned store is rejected even when its ID is submitted directly.
- A transfer is denied unless the user is authorized for both source and destination.
- A user with no store assignments receives no implicit global operational access.
- Elevated cross-store access is granted only by the explicit elevated-role/permission policy; it does not remove the primary-store requirement for POS.
- Assignment and primary-store changes produce accurate audit records.
- Existing sales, held sales, stock movements, transfers, purchases and returns retain their original store after assignment changes.
- Existing single-store workflows and unrelated module permissions continue to work.

ENH-322 is a cross-cutting access-control change. Implement it incrementally and test each layer before broadening it to the next module. Do not combine it with unrelated UI redesigns or refactorings.

## Approved employment and authorization distinction (19 December 2026)
One official current position per business employment context by default; multiple authorized functional roles, controlled activation and temporary delegation are separate from employment appointments. Preserve position history. Genuine concurrent employment is a future explicit exception requiring distinct employment contexts. EF-E/F must validate role activation, tenant/branch scope, entitlements and separation of duties across switches; changing roles cannot bypass transaction-level conflicts. Apply cardinality review before each model implementation.


## Approved enterprise foundation alignment (19 December 2026)

This section supersedes earlier fixed-role and mandatory organization assumptions. Retain identity, business ownership, personnel lifecycle, branch assignments and organization history. Platform governance is separate from tenant governance; routine platform administration must not confer tenant operational access. One login may hold different governance relationships in different businesses. Owners and administrators may receive explicit operational roles without duplicate personnel records.

Job positions describe employment, not permissions. Register personnel independently of operational access. Position recommendations require explicit authorized role assignment; changing a position must not silently change access. Functional roles are business-owned, multiple and scoped per assignment. Evaluate permission and resource scope together, never as independent unions. Developer-owned stable module/action definitions describe implemented capabilities, including workflow, reporting, import/export and sensitive actions. Business administrators may customize copies of default role templates within delegation limits; new actions are denied by default and template updates must not overwrite tenant customizations.

Distinguish installed/released modules, subscription entitlement, business enablement, dependencies, action-specific readiness and authorization. Setup access must remain possible before operational readiness. Owner-only businesses need not create personnel, positions or organization units unless a specific operation requires them. Preserve records on disablement; expiry/read-only/export policy remains to be decided. Central authorization must enforce active identity, business context, entitlement, readiness, action, scope and business rules on server-side entry points, including APIs and imports/exports. Navigation is not authorization.

### Delivery sequence
- EF-A.1: audit legacy roles, grants, overrides, registration/import and operational consumers; document migration mapping and UI inventory.
- EF-B (PR 79): authorized business search, position-centric personnel assignment, reusable bulk import for unit types, units, positions and assignments. Validate tenant boundaries, duplicate/no-op handling, explicit replacement, history and hierarchy cycles. Retain individual personnel workflows.
- EF-C: module/plugin and action registry, dependencies and setup definitions.
- EF-D: entitlements, enablement, readiness.
- EF-E: governance classifications, functional roles/templates, recommendations and assignment UI.
- EF-F: centralized scoped authorization and delegation.
- EF-G: workspaces, dynamic navigation, My Modules and progressive onboarding.
- EF-H: legacy migration and fresh/populated business security acceptance.
- EF-I: operational module integration.
- EF-J: Time and Attendance reference plugin.

Keep legacy enforcement until controlled migration with equivalent or intentionally revised access verified. Never combine legacy and new grants as an unrestricted union. Do not delete role fields or data prematurely. Local MariaDB migration compatibility and full regression plus product-owner acceptance remain required for PR 79. UI standards are in [UI/UX quality standard](UI_UX_QUALITY_STANDARD.md). This is approved target design, not a claim of implementation.

## ENH-322 shared navigation presentation
The layout now groups the existing authorized links, separates platform tools, and provides search, compact and mobile navigation. This implements the presentation portion of EF-G early. Menu order and destinations remain code-controlled. No new access is granted. EF-C registry synchronization, EF-D entitlements, EF-E roles and EF-F authorization remain prerequisites for publishing configurable workspaces and menu order. Validate with platform, owner and restricted personnel accounts before release.
