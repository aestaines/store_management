# Product master roadmap — 17 December 2026

Living planning baseline. Checked items require verified implementation and acceptance; unchecked items are targets, not commercial promises. Existing ENH backlog and module-specific designs remain authoritative for detailed requirements. ENH-322 is in progress; this document does not certify existing modules or replace regulatory review.

## Delivery checklist

- [ ] Foundation: complete ENH-322, unified business directory, platform/business user separation, scoped roles and permissions, personnel activation, settings filters/counts/pagination, protected photos, tenant-safe audit and exports. One global login, separate business admin and staff memberships, explicit branch assignments and primary POS store. No empty-scope global fallback. Verify every module, API, background job, cache and file boundary.
- [ ] Retail release: POS terminal leases, checkout/idempotency, split payments and proof review, returns, receipts, inventory batches/expiry/FEFO, stock counts/transfers/adjustments, purchases/suppliers, catalog/pricing/promotions, customers/expenses, reports. Reconcile and verify existing implementations; invoice allocation, X/Z readings, cash float/handover, electronic journal, BIR approvals and statutory discounts require applicability review. Physical device registration and card terminal integration are future work.
- [ ] Notifications: persistent recipient-scoped events, bell/unread count, history, read state independent of approval, actionable links, polling then real-time, retry/outbox, deduplication, preferences and mandatory notices. Invoice usage 70/85/95%, permit expiry, payment review and operational alerts.
- [ ] Ownership transfer (ENH-322): current owner or authorized platform initiator, eligible active recipient, reason and reauthentication, one pending request per business, proposed seven-day expiry, cancel/reject/expire without changing ownership, explicit recipient acceptance and atomic revalidation/locking. Notify both parties; preserve history. Former owner default remove administrative authority, optional retain as administrator with cleared grants and explicit new grants; independent staff membership reviewed separately. Never deactivate global login or other business access. Legal taxpayer change may require separate entity; no automatic legal registration changes.
- [ ] Approval center: scoped configurable approval chains, separation of duties, no self-approval where required, escalation/reminders, audit and idempotency; chat/read receipts never approve transactions.
- [ ] HR/timekeeping: employee ID cards, departments/positions/org chart, schedules including overnight/split/reliever/rest days, server timestamps, time in/out/break, kiosk and ID+PIN, DTR, lateness/undertime/absence, raw immutable logs plus audited corrections, leave/overtime requests and balances, exports. Optional POS attendance enforcement, never interrupt checkout, no automatic clocking on login/logout. Multi-business isolation; overlapping duty policy to confirm. RFID/GPS/biometrics later after privacy and hardware review. Payroll later with effective-dated Philippine labor/tax/contribution rules and professional validation.
- [ ] Commerce: customer portal/consent, selected branch default selling warehouse only, stock reservation and fulfillment rules, bulk ordering lead time, COD/verified payment callbacks, delivery dispatch/driver/vehicle/status, internal transfers, loyalty ledger/card, returns and customer tracking.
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

The CEO has selected **AESBizNiz Technologies** as the working company name. See [Company and Product Charter](COMPANY_AND_PRODUCT_CHARTER.md) for governance, branding, funding and additional candidate modules. Legal registration and trademark clearance remain pending.
