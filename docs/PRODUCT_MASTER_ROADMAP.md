# Product Master Roadmap

Canonical delivery priorities and progress. Updated 19 December 2026. The current sequence below supersedes earlier sequencing; detailed historical plans are retained for context, not as current status evidence.

[ERP foundation review and database rehearsal](ERP_FOUNDATION_REVIEW.md) documents the EF-A.1 baseline and unresolved tenant boundaries.

## Current delivery sequence
Approved direction: 2026-12-18. This is a requirements and sequencing document, not a claim of implementation. It supersedes conflicting delivery sequencing in earlier ENH-322 plans.

## Enterprise foundation checkpoint — approved 19 December 2026

This checkpoint extends Phase 1 and takes precedence over conflicting older sequencing. Architecture decisions: [Approved enterprise core and plugin architecture](PROJECT_ARCHITECTURE_AND_DEVELOPMENT_ROADMAP.md#approved-enterprise-core-and-plugin-architecture-19-december-2026). PR #76 is merged (master baseline 928883d); bulk personnel onboarding and scoped authorization foundation are delivered in source. Operational staff access remains restricted; configuration is not authorization. No new enterprise foundation feature is marked complete by this documentation.

| Batch | Target | Acceptance gate |
|---|---|---|
| EF-A | Source audit and architecture baseline | Inventory current identity, memberships, role/override services, migrations, routes and sidebar; reconcile existing data and legacy permissions; record compatibility plan. |
| EF-B | Organization and positions | Tenant-owned optional hierarchy, no cycles/cross-tenant links; titles independent of access; preserve personnel. |
| EF-C | Module/plugin and permission registry | Stable code-controlled manifests, validated dependencies/routes, idempotent synchronization, new capabilities denied by default. |
| EF-D | Entitlement foundation | Configurable plan-module relationships and explicit existing-business compatibility; no billing or commercial pricing commitment; server-side entitlement checks. |
| EF-E | Dynamic roles and assignments | Protected templates, tenant custom roles, multiple scoped roles, grant limits, override precedence, audited changes and safe legacy migration. |
| EF-F | Central authorization | Active account/membership, tenant/branch/resource scope, entitlement, permission and transaction rules; fail closed; no staff bypass. |
| EF-G | Workspace/navigation management | Database-driven groups/items/order, platform-only configuration, collapsible sidebar, authorized tabs/search, empty-group hiding, mobile and appearance compatibility. |
| EF-H | Migration and account acceptance | Fresh and populated DB tests, no seed dependency, preserve account lifecycle/imports/branch assignments and legacy behavior; exact-head CI, manual UI, FAQ. |
| EF-I | Operational integration | Continue catalog ownership and other tenant isolation phases below; enable staff access module by module only after verified backend and UI parity. |
| EF-J | Reference plugin | Time & Attendance after core/retail isolation gates; own schema, manifest, scoped permissions, entitlement, navigation, integration and disable/retention tests. |

All batches are pending except this architecture documentation checkpoint (pending PR review). Use consolidated incremental PRs, targeted local/manual checks and full security/migration regression at integration gates. Do not remove existing middleware restrictions prematurely. Preserve deferred purchase PR #66 until scope review.

Design now, deliver later: scheduled delegation, advanced approvals, business groups/regions, full subscription billing, external portals, independent plugin packages, managed installation/upgrades, SDK and marketplace, isolated third-party execution. No arbitrary code uploads, automatic data deletion, new cloud purchases or production commercial commitments.

Long-term delivery order: enterprise foundation -> secure retail ERP -> digital commerce/logistics -> workforce (reference attendance plugin, HRIS) -> finance/payroll -> collaboration/projects -> advanced operations/manufacturing/assets -> BI/AI. Evaluate CRM, compliance and integrations across these phases. Existing detailed commercial proposal remains illustrative; plan names, feature matrix and prices require separate approval. Track EF batches against existing ENH-322/Jira work, avoiding duplicate issue IDs; Jira reconciliation is outstanding until verified.

## Phase 1 — Complete account management
Existing pending personnel registration, role/branch assignment and readiness checks are the foundation.
1. Secure email invitations for pending personnel; reuse the administrator invitation security pattern where appropriate. Default expiry 24 hours; store only token hashes; single use; cancellation and resend invalidate prior codes; recheck inviter authority and staff readiness at acceptance. Rate limit and audit without logging secrets.
2. Password setup and activation; validate business, role, active assigned branches and primary branch. Activate atomically. Administrator-assisted activation is also required, with a secure temporary credential and mandatory first-login password change before access. No permanent administrator-known passwords.
3. Pending, Invited, Expired, Active and Inactive UI states; deactivation, reactivation, session revocation and password reset. No direct activation bypass.
4. Allow controlled account testing only after fail-closed access restrictions are verified; deny unverified operational endpoints, including direct URLs and APIs. No production personnel activation until tenant isolation is verified. Do not grant legacy global roles to bypass restrictions.
5. CSV and XLSX batch registration: downloadable templates, employee ID, username, email, names, permitted role, branch codes and primary branch; optional contact details subject to model review. Business determined by authorized context, never uploaded tenant ID. No passwords or activation codes. Validate file type, size, row limits, schema and all rows; reject macros/formulas and protect spreadsheet exports against formula injection.
6. Preview valid and rejected rows before confirmation; import valid rows as Pending only, revalidate on commit, handle concurrent duplicates safely. Never overwrite or silently attach existing identities. Flag duplicate emails/usernames/employee IDs, missing/invalid fields, unauthorized roles/branches and multiple errors. For foreign account conflicts use generic messages without disclosing other tenants.
7. Download rejected rows as CSV/XLSX with original columns, original row, error code(s), validation notes, suggested action and editable administrator notes. Re-upload directly; ignore stale generated error columns, revalidate against current database, preserve authorized remarks. Import history includes actor, time, filename, counts and protected correction reports with limited retention. Bulk send/resend invitations with permission checks and confirmation.
8. Automated tests, GitHub Actions, manual acceptance using fresh local database and existing accounts (no transaction seed required), documentation and FAQ. Test email and assisted activation, expiry/replay, invalid assignments, duplicate imports, corrected re-upload, direct URL denial and session revocation.

## Phase 2 — Business-owned catalog
BusinessEntity is the tenant boundary. Product belongs to exactly one business; variants inherit ownership. Scope SKU and barcode uniqueness to business, allowing the same manufacturer barcode across independent businesses. Businesses independently configure units, prices, categories, subcategories, brands, tax and expiry settings. Shared immutable system references may be used where appropriate; custom UOM and conversions must be tenant-scoped. Product-to-branch availability is separate from ownership and stock; assign only branches of the owning business. Warehouse inventory remains variant + warehouse; POS and online availability must respect branch assignment and stock rules. Online storefront uses the selected branch's default warehouse. Enforce scope in forms, services, selectors, direct URLs, APIs, import/export and reports. Review existing schema and transactions before migration; never copy shared products indiscriminately or lose historical references. Resolve ambiguous ownership explicitly.

## Phase 3 — Other business master data
Scope suppliers, customers and business-specific settings to BusinessEntity. Platform identity can have multiple authorized business memberships; branch operational assignments remain separate. Branch belongs to business; POS terminal and warehouse belong to branch. Permissions apply within authorized context.

## Phase 4 — Operational isolation
Complete inventory, purchases, POS/sales, promotions, expenses and financial authorization using tenant-owned master data. Preserve completed work and defer further operational changes while Phase 1 is in progress. Purchase PR #66 is deferred, not assumed merged. Verify current PR status before resuming. Supplier financial isolation remains outstanding.

## Phase 5 — Production readiness
Tenant-scoped dashboards/reports, cross-tenant regression tests, security review, migration rehearsal, end-to-end acceptance and user manual. Do not certify isolation based solely on readiness diagnostics.

## Delivery gates
Use incremental PRs, automated CI and manual UI go signals. Include CSRF protection on state-changing forms. Track requirements in Jira and update FAQ/user documentation as features ship. No schema changes or operational access expansion are authorized by this documentation alone.

## Personnel identification backlog


ENH-322: optional business-scoped personnel portrait, private authorized retrieval, JPEG normalization, upload/replacement/removal audit events. Maximum upload 2 MiB, 16 megapixels, output up to 800 pixels per side. Stored in a separate database table to avoid public media exposure.

Backlog: employee ID cards (CR80, front/back, individual/bulk PDF printing, branding, optional barcode/QR without login authority); organizational chart (designation, department, reporting manager independent of permissions); future attendance integration. Do not expose sensitive employee details on physical cards.

## Broader product planning baseline (17 December 2026)


Living planning baseline. Checked items require verified implementation and acceptance; unchecked items are targets, not commercial promises. Existing ENH backlog and module-specific designs remain authoritative for detailed requirements. ENH-322 is in progress; this document does not certify existing modules or replace regulatory review.

## Delivery checklist

- [ ] Foundation: complete ENH-322, unified business directory, platform/business user separation, scoped roles and permissions, personnel activation, settings filters/counts/pagination, protected photos, tenant-safe audit and exports. One global login, separate business admin and staff memberships, explicit branch assignments and primary POS store. No empty-scope global fallback. Verify every module, API, background job, cache and file boundary.
- [ ] Retail release: POS terminal leases, checkout/idempotency, split payments and proof review, returns, receipts, inventory batches/expiry/FEFO, stock counts/transfers/adjustments, purchases/suppliers, catalog/pricing/promotions, customers/expenses, reports. Reconcile and verify existing implementations; invoice allocation, X/Z readings, cash float/handover, electronic journal, BIR approvals and statutory discounts require applicability review. Physical device registration and card terminal integration are future work.
- [ ] Notifications: persistent recipient-scoped events, bell/unread count, history, read state independent of approval, actionable links, polling then real-time, retry/outbox, deduplication, preferences and mandatory notices. Invoice usage 70/85/95%, permit expiry, payment review and operational alerts.
- [ ] Ownership transfer (ENH-322): current owner or authorized platform initiator, eligible active recipient, reason and reauthentication, one pending request per business, proposed seven-day expiry, cancel/reject/expire without changing ownership, explicit recipient acceptance and atomic revalidation/locking. Notify both parties; preserve history. Former owner default remove administrative authority, optional retain as administrator with cleared grants and explicit new grants; independent staff membership reviewed separately. Never deactivate global login or other business access. Legal taxpayer change may require separate entity; no automatic legal registration changes.
- [ ] Approval center: scoped configurable approval chains, separation of duties, no self-approval where required, escalation/reminders, audit and idempotency; chat/read receipts never approve transactions.
- [ ] HR/timekeeping: employee ID cards, departments/positions/org chart, schedules including overnight/split/reliever/rest days, server timestamps, time in/out/break, kiosk and ID+PIN, DTR, lateness/undertime/absence, raw immutable logs plus audited corrections, leave/overtime requests and balances, exports. Optional POS attendance enforcement, never interrupt checkout, no automatic clocking on login/logout. Multi-business isolation; overlapping duty policy to confirm. RFID/GPS/biometrics later after privacy and hardware review. Payroll later with effective-dated Philippine labor/tax/contribution rules and professional validation.
- [ ] Commerce: customer portal/consent, selected branch default selling warehouse only, stock reservation and fulfillment rules, bulk ordering lead time, COD/verified payment callbacks, delivery dispatch/driver/vehicle/status, internal transfers, loyalty ledger/card, returns and customer tracking.
- [ ] Collaboration acceptance — [Internal mail, platform announcements and business chat](COLLABORATION.md). Verify multi-recipient delivery, drafts, manual outbox, audience controls, participant isolation and membership revocation under the subscribed module.
- [ ] Foundation acceptance — [Master data lifecycle](COLLABORATION.md#master-data-lifecycle). Check blocked controls, direct requests, history and reassignment before retirement.
- [ ] Business chat: direct messages, scoped personnel search/photo, separate business workspaces, unread/read state, history/pagination, groups, branch channels, announcements, attachments, mentions, transaction-linked discussions. Active eligible membership and participant authorization on every request/socket; no cross-business messaging or automatic owner/platform access to private conversations. Revoke live access on membership loss. Voice/video calls deferred.
- [ ] Social workspace: personal profile, business-specific timeline, connections/requests, audience business/branch/connections/selected/private, text/images/video/audio/documents, reactions/comments, mentions, polls/events, moderation/report/block, retention and quotas. No public or cross-tenant feed. Official employment data separate from editable profile. Optional module; moderation access explicit/audited.
- [ ] SaaS: versioned plans/features/limits, subscription-to-business mapping, add-ons, usage metering, invoices/payment verification, trials/renewals/upgrades/downgrades, client portal and platform dashboard. Entitlement AND tenant AND permission checks server-side. No deletion on downgrade; no interruption of active checkout. Export/retention/legal policy before suspension. Custom domains and dedicated deployment options.
- [ ] Finance expansion: general ledger/chart of accounts, AP/AR, supplier/customer statements, cash/bank reconciliation, costing/COGS, financial statements, budgeting, fixed assets, payroll posting. Accounting review and balanced immutable journal with reversals.
- [ ] Additional candidate modules (not approved scope): CRM/support tickets, procurement requisitions/approvals, supplier returns, replenishment/forecasting, asset maintenance, document management, task/project management, training/onboarding, API/webhooks, accessibility/localization, offline POS feasibility and conflict-safe synchronization, analytics/BI. Prioritize by customer demand.
- [ ] Production readiness: staging and CI/CD, automated migration checks, secrets, MFA, rate limits, security review, privacy/retention/data export, backup restore drills, monitoring/alerting, load tests, support runbooks, user manuals, acceptance tests and release gates.

## Commercial proposal — illustrative, not validated or available for sale

| Plan | PHP/month | Businesses | Branches | POS | Active users | Warehouses | SKUs | Storage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Basic | 999 | 1 | 1 | 1 | 5 | 1 | 2000 | 2 GB |
| Silver | 2499 | 1 | 3 | 5 | 20 | 6 | 10000 | 10 GB |
| Gold | 4999 | 2 | 10 | 20 | 75 | 30 | 50000 | 50 GB |
| Platinum | 9999 | 5 | 25 | 50 | 250 | 100 | 200000 | 200 GB |
| Enterprise | Quote | Custom | Custom | Custom | Custom | Custom | Custom | Custom |

Basic: POS/catalog/barcodes, receipts/tax/discount controls, inventory/counts/adjustments, returns/split payments, standard reports/exports/readings, personnel/roles, ownership workflow, notifications/audit. Silver adds purchasing/suppliers, transfers, expiry/batches, warehouses, expenses, advanced promotions, branch/admin management, ID cards, attendance/DTR/schedules. Gold adds multi-business administration, leave/overtime/org chart, chat/groups/branch announcements, image/document sharing, commerce/bulk orders/loyalty/delivery/customer tracking and advanced dashboards. Platinum adds payroll, social profiles/feed/connections/reactions/comments, video/audio, advanced approvals, transaction discussions, consolidated reports, storefront/payment integration/custom domain. Enterprise adds custom limits, API/SSO/integrations/dedicated infrastructure and contractual SLA. Mandatory security, backups and applicable regulatory controls are universal; no advertised feature until release verified.

Proposed monthly add-ons PHP: branch 499, POS 299, active user 99, warehouse 199, 10 GB 199, attendance 499, chat 499, social 999, payroll 1499, storefront 999, custom domain 299. Eligibility and usage limits required. Annual base price ten months (add-ons twelve), 14-day trial, seven-day grace, proposed 90-day post-cancellation retention subject to law/contracts; renewal reminders 30/15/7/3/1 days where applicable. Upgrades prorated after payment, downgrade next cycle with excess allocation resolution. Setup/migration/training/hardware/integration quoted separately. Validate margins, taxes, payment fees, support and storage/egress before publishing; Basic/Silver/Gold first only when corresponding features ready.

## Infrastructure architecture

Start with modular Django monolith, not microservices. Existing Windows/Docker/MySQL development; separate staging and production. Use storage abstraction (Django storage API), private filesystem locally, S3-compatible object storage in production. Database stores tenant, owner, classification, object key, checksum, size, scan status, retention and access metadata, not large media blobs. Migrate existing binary/private files only via verified resumable migration; preserve originals until verified.

```mermaid
flowchart TD
  U[Browser / POS / Mobile] --> E[DNS TLS WAF / Load balancer]
  E --> A[Django ASGI app replicas]
  A --> D[(Managed MySQL)]
  A --> R[(Redis / channel layer)]
  A --> Q[Durable job queue / transactional outbox]
  Q --> W[Workers: scan, thumbnails, FFmpeg, reports]
  A --> S[Private object storage]
  W --> S
  U -. Authorized short-lived upload/download .-> S
  D --> B[Encrypted independent backups]
  S --> B
  A --> M[Monitoring and audit]
  W --> M
```

Preferred funded production candidate: AWS Singapore region subject to latency, privacy and cost assessment; S3 Standard private buckets, RDS MySQL, ECS/Fargate or EC2, ALB, ElastiCache, SQS, CloudWatch, Secrets Manager/KMS, Route 53/ACM, optional CloudFront with signed access. Multi-AZ DB/app deployment as budget and availability requirements justify. Alternative providers: Azure Blob, Google Cloud Storage, Cloudflare R2, Backblaze B2; evaluate durability, region, egress, support, data processing agreements, compatibility and restore tests. Do not claim equivalent reliability without assessment.

Upload flow: authorize tenant/feature/quota, issue short-lived scoped upload, quarantine, validate actual type/size/checksum, scan malware, transcode in isolated worker, finalize only clean objects, authorize every download, short-lived signed URL, audit sensitive access. No public buckets; random tenant-scoped keys are not authorization. Reserve quotas atomically, clean orphan uploads, rate limit, protect backups with separate credentials, encryption/versioning and retention; Object Lock only where appropriate. Proposed media caps: profile 2 MB, cover 5 MB, image 10 MB, video 100 MB, audio 20 MB, document 25 MB. Reassess cost and privacy. S3 durability is not a backup guarantee: https://docs.aws.amazon.com/AmazonS3/latest/userguide/DataDurability.html

Phases: local development -> isolated staging -> modest production with managed DB/object storage and tested recovery -> redundant app/DB, queue/workers, CDN -> dedicated enterprise options. No purchases now. Measure storage, requests, egress, transcoding, DB, compute, backups, monitoring and support; budget alarms and per-tenant quotas. Define RPO/RTO and test recovery before SLA. Avoid storing sensitive media in public CDN caches. No Kubernetes until demonstrated need.

## Governance

For each enhancement: requirements and acceptance criteria, process flow, architecture/data model, UI wireframe, threat/privacy review, migration/rollback, tests, CI exact-head evidence, manual acceptance, user guide/FAQ, release notes. Jira work items should reference this roadmap and existing ENH identifiers; do not invent duplicate IDs. Track dependencies and status, not arbitrary deadlines. Finish ENH-322 and tenant isolation before exposing collaboration or payroll to clients. No infrastructure spend or legal/commercial commitments authorized by this document.


## Company identity

The CEO has selected **AESBizNiz Technologies** as the working company name. See [Company and Product Charter](PROJECT_ARCHITECTURE_AND_DEVELOPMENT_ROADMAP.md#company-and-product-charter) for governance, branding, funding and additional candidate modules. Legal registration and trademark clearance remain pending.

## Approved account refinements — 2026-12-18

- Standardize Business Users directory, administrator index and membership list, and personnel pagination: 10/25/50/100, record counts, numbered navigation, retain filters within each listing.
- Personnel permission overrides: one identity and assigned role, per-business membership Allow/Deny/Inherit, explicit denial, scoped branch and active-account checks, audit, reset to role defaults. Owner/platform authority; delegated administrators only with explicitly bounded grant authority. No self-elevation or administrative ownership grants. Review overrides on role changes and reactivation. Preserve history. Implement resolver and endpoint authorization tests before operational access; existing restricted-personnel middleware remains in force until tenant isolation is verified.

### Status action UX convention (Dec 18, 2026)
Simple status changes should use confirmation modals on the originating listing, with CSRF-protected POST, server-side authorization, clear consequences, and preservation of search, filters and page size/page on return. Complex workflows retain dedicated screens. Apply incrementally; existing screens are not all converted yet.


## Approved account experience enhancements (2026-12-18)

These are approved implementation backlog items, not completed features. Complete personnel permission overrides first, then branded email and appearance preferences before consolidated account acceptance.

### Branded transactional email

- AESBizNiz Technologies / AESBizNiz ERP official identity, consistent professional header, footer, typography and responsive email-compatible inline CSS.
- Reusable Django HTML templates with plain-text alternatives via multipart email; clear subjects, personalized recipient and business context, clickable action buttons and fallback URLs.
- Apply to existing personnel and administrator invitations, password reset and other existing transactional emails; reuse for future notifications.
- Preserve existing secure invitation code, expiry, single-use and authorization checks. Never include permanent passwords. Validate trusted public URL configuration before production.
- Future tenant logos and branding are configurable without losing platform identity. Test HTML/plain-text parity, escaping, links, expiry messaging and mobile/email-client compatibility.

### Personal appearance and dark mode

- Default AESBizNiz Signature light theme. Candidate palettes: Modern Light, Professional Dark, Emerald Green, Royal Purple and Slate Gray.
- Separate palette from Light, Dark and System (device preference) display modes; quick sun/moon toggle in navigation and profile appearance settings with preview and reset.
- Persist preferences per account across browsers/devices. Personal appearance must not modify business settings or other users' preferences.
- Centralized CSS custom properties and Bootstrap color modes; cover navigation, dashboards, forms, tables, modals, dropdowns, charts, notifications and POS.
- Maintain semantic status colors, accessible contrast and keyboard focus. Personal themes do not alter official invoices, receipts, regulatory documents or branded emails.
- Optional compact spacing and collapsed sidebar preferences; future tenant branding is separate.
- Validate default and saved preferences, cross-device persistence, system mode, responsive layouts, contrast and all supported modules. Update FAQ and user documentation.


### Personnel permission configuration acceptance (PR 73)

Configuration only: no operational access is granted by this editor. Owner/platform may configure eligible operational codes for pending or active single-business personnel. Administrative and regulatory codes are excluded. Role changes require resetting overrides first. Reopening personnel with saved overrides requires owner/platform authority and resets overrides with an audit record. Delegated administrators may edit only explicitly mapped codes when granted both staff_access.manage and the matching business capability. Unmapped codes and role changes remain owner/platform-only. Operational authorization remains outstanding.

Manual acceptance after CI: open the shield action, review grouped role defaults, save Allow/Deny/Inherit, revisit to verify saved configuration, confirm reset, verify filters are preserved, verify role change is blocked until reset, verify cross-business access is rejected, deactivate and reopen with saved overrides and check audit history. Restricted personnel must remain unable to access operational modules.
