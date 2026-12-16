# Project Architecture and Development Roadmap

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

The current access design is centered on a single `User.store` assignment and the shared `scoped_store_id()` / `scope_store()` helpers. The existing behavior must be reviewed carefully before implementation: users with `accounts.manage_settings` can bypass the current store filter, and users without an assigned store can also receive an unfiltered queryset. Neither condition is a safe substitute for explicit operational access.

ENH-322 introduces deliberate store assignments while keeping POS duty location separate from broader operational access. The implementation must be based on the live models, forms, views, services and tests on GitHub master; this document records the approved target behavior, not a decision to force a particular database implementation before inspection.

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


## 15. End-to-end product journey and user stories

The product-wide target journey is maintained in [End-to-End Product Journey and User Stories](END_TO_END_PRODUCT_JOURNEY_AND_USER_STORIES.md). It covers the public visitor/landing-page experience, inquiry and onboarding decisions, authentication, first-time business setup, user/store access, dashboard, catalog, suppliers and purchasing, inventory, customers, POS, payment-proof verification, promotions, expenses, cashier accountability, reports, compliance, help/support, non-functional requirements, QA strategy and release gates.

Use the journey guide as the product requirements and acceptance reference across modules. It intentionally distinguishes target behavior from verified implementation. Do not treat a planned journey step as shipped merely because it is documented. Keep the backlog as the implementation-status authority, this roadmap as the architecture/dependency authority, and the module-specific guides as the detailed operational references. Resolve the open decisions in the journey guide before building commercial or regulatory behavior that depends on them.


## 16. Delivery & Dispatch Management — ENH-324

### 16.1 Domain boundary

Add Delivery & Dispatch as a logistics coordination module with two delivery types:

- **Internal:** Branch-to-branch or warehouse-to-warehouse movement, linked to Inventory Transfers. The transfer remains authoritative for stock reservation, in-transit balance and destination receipt; the delivery record coordinates driver, vehicle, schedule, dispatch and proof/receiving events.
- **External:** Customer/business delivery, linked to the originating Sales Order or Sale. Sales remains authoritative for the sale, payment and stock deduction; the delivery record coordinates fulfillment, transport and delivery confirmation.

Never create duplicate stock movements, sales, payments or refunds in the delivery module.

### 16.2 Core capabilities

- Delivery dashboard and searchable delivery register.
- Internal/external delivery records and originating transaction references.
- Reusable driver records, including company staff and authorized third-party personnel.
- Reusable vehicle records with plate/reference, type, capacity, ownership/provider and active status.
- Dispatch scheduling, assignment/reassignment and availability/conflict validation.
- Product-level prepared, dispatched, received/delivered, damaged, missing, refused and returned quantities.
- Scheduled dispatch, actual dispatch, estimated arrival, actual arrival, completion and return timestamps.
- Receiver confirmation, notes and private proof-of-delivery attachments/signature/photo where appropriate.
- Controlled exception handling for partial, failed, cancelled and returned deliveries.
- Delivery expenses/fees and operational reporting.

### 16.3 Invariants and controls

1. Validate permissions and explicit store access for every action; internal deliveries require access to both source and destination.
2. Validate warehouse/store relationships on the server, including all submitted IDs.
3. Internal delivery must reference a transfer and must not post a second stock deduction or receipt.
4. External delivery must reference an eligible order/sale and must not post a second sale, payment or stock deduction.
5. Record actual event times server-side with the acting user. Keep planned/estimated values distinct; corrections require reason and immutable history.
6. Prevent driver/vehicle schedule conflicts according to configured availability and turnaround rules.
7. Partial/failure/refusal/return outcomes require explicit quantity and inventory/payment resolution; no silent restock or refund.
8. Audit assignments, dispatch, arrival, receiving, completion, exceptions, cancellations, proof changes and expense reconciliation.
9. Protect customer addresses, driver personal information and proof-of-delivery files with least-privilege access and private storage.

### 16.4 Delivery sequence

1. Foundation: records, delivery types, drivers, vehicles, assignment, schedule and dispatch.
2. Completion: receiving, proof of delivery, partial/failure/return and quantity reconciliation.
3. Finance/reporting: delivery expenses, fees, reconciliation and operational reports.
4. Advanced logistics: multi-stop routes, notifications and optional GPS tracking after technical, privacy and provider review.

See Journey R in docs/END_TO_END_PRODUCT_JOURNEY_AND_USER_STORIES.md for user stories and detailed acceptance criteria. ENH-324 is planned and must not be represented as implemented until code, automated tests, database verification and user workflow testing are complete.


## 17. Omnichannel commerce and central Order Management — ENH-325

### 17.1 Architecture objective

Extend the existing store/branch POS and inventory product with an owned customer-facing online storefront and future sales channels, without creating parallel product, stock, payment or delivery ledgers.

Target channels may include:
- Physical POS transactions.
- The retailer's branded online storefront/customer portal.
- Staff-assisted orders entered by authorized employees.
- Future marketplace/channel connectors, subject to separate commercial and technical validation.

All channels should use shared catalog, customer, pricing, tax, promotion, inventory availability, order, payment, fulfillment and reporting services. A multi-retailer marketplace is a later product decision; the initial online model should support a retailer's own branded storefront.

### 17.2 Central Order Management boundary

Introduce a central Order Management capability as the orchestration layer for customer orders from online and other non-POS channels. It should own order identity, order lines and snapshots, customer/address snapshots, selected fulfillment branch, order status, acceptance, cancellation policy, preparation progress and links to payment, stock reservation and delivery records.

Keep domain ownership explicit:
- **Order Management:** Order lifecycle and orchestration.
- **Catalog/pricing/promotions:** Product publication, channel eligibility, price/tax/discount calculation.
- **Inventory:** Available-to-promise calculation, warehouse/batch allocation, reservations and stock movements.
- **Sales:** Completed/posted sale and its legal/accounting transaction lifecycle.
- **Payments:** Payment attempts, provider references, confirmation, collection, refunds and reconciliation.
- **Delivery & Dispatch (ENH-324):** Driver/provider, dispatch, tracking, proof of delivery and delivery exceptions.
- **Customers:** Customer identity, profile, consent and order ownership.

An order is not itself a sale, payment, stock movement or delivery. Link these records using stable references and explicit state transitions. Do not duplicate authoritative ledgers in Order Management.

### 17.3 Customer-selected branch and default selling-warehouse policy

1. Customer provides a delivery area/address or chooses pickup and sees only active branches that accept online orders and can serve the requested fulfillment method.
2. Recommend the nearest eligible branch when reliable location/address data is available, but let the customer select another eligible branch.
3. Persist the chosen branch as the order's fulfillment store. Changing address, branch or fulfillment method requires a full cart/eligibility/price/stock revalidation.
4. Do not aggregate every warehouse belonging to the branch. For the first release, online sellable stock comes only from that branch's designated default warehouse/location (Warehouse.is_default=True), which is also the POS operating location. It should represent the Storefront/Floor or other designated selling location.
5. Stock in secondary Backroom, stockroom or Warehouse locations is internal branch inventory, not online-sellable stock. It becomes eligible only after an authorized Inventory Transfer replenishes the default selling location. Example: if Storefront holds 5 and Warehouse1 holds 50, online availability is based on 5, not 55; after transferring 20 to Storefront, availability may rise accordingly.
6. Preserve is_default as a store-scoped operational default; POS already uses the store's default warehouse. For branches accepting online orders, validate that the default location is active and suitable for selling. If it is missing or invalid, do not silently fall back to another warehouse or publish stock.
7. Calculate available-to-promise from eligible on-hand stock in the default location only. Subtract reservations/commitments and exclude damaged, quarantined, expired and otherwise ineligible stock; apply safety stock and online channel rules.
8. The customer selects a branch, never a warehouse. Staff/system record the exact default warehouse/location and batch/lot for picking and reservation. Do not expose internal location names, bin details or sensitive stock figures to customers.
9. Replenishment from secondary warehouses must use the existing Inventory Transfer workflow and its audit/stock ledger; do not create a parallel ecommerce replenishment ledger.
10. Revalidate at cart refresh and atomically reserve stock from the default location at checkout. Prevent concurrent overselling and audit controlled release of abandoned reservations.
11. Additional online-picking locations or fulfillment zones may be supported later only through an explicit branch-level policy and tested picking workflow; stock must never become sellable merely because it exists in another warehouse.

### 17.4 Delivery promise and readiness orchestration

Do not promise a precise delivery time solely from order placement. Maintain separate:
- Preparation estimate and actual preparation/ready events.
- Delivery estimate or selected delivery window.
- Courier/driver assignment and booking.
- Actual dispatch, arrival and completion timestamps.

For the first release, default to **ASAP after the order is accepted, picked and packed**, showing a provisional preparation range and delivery ETA range. Where the provider supports it, obtain an early quote/estimate for checkout but normally confirm the courier booking close to readiness to reduce driver waiting and cancellation. Scheduled delivery should be offered only when branch preparation capacity and driver/provider capacity can be reserved together. Store pickup uses a ready-for-collection notification. Delays, provider unavailability, quote changes and failed delivery require explicit customer communication and controlled alternatives.

### 17.5 Dependencies and implementation sequence

- **ENH-322:** Explicit user-to-store access and warehouse scoping are foundational for staff branch operations and safe fulfillment.
- **ENH-324:** Delivery & Dispatch provides the internal logistics record and provider/driver orchestration. ENH-325 should integrate with it, not create a parallel delivery module.
- **Inventory foundation:** Warehouse-level stock balances, reservations, batches/expiry eligibility and concurrency-safe allocation must be verified before exposing online availability.
- **Sales/payment foundation:** Define the exact event at which an online order becomes a posted sale and how payment capture/collection, refunds and reconciliation link to it.
- **Customer foundation:** Keep customer accounts separate from employee accounts; support guest checkout only with secure ownership verification.

Suggested sequence:
1. Online catalog publication, customer identity/guest policy, branch discovery and branch selection.
2. Branch-aware available-to-promise service and warehouse allocation/reservation.
3. Cart, checkout, central Order Management and staff order acceptance/pick/pack workflow.
4. COD/manual payment proof and hosted gateway integrations with webhook verification and reconciliation.
5. ASAP/scheduled delivery and pickup, ENH-324 integration, courier adapters and customer notifications/tracking.
6. Advanced branch routing, split fulfillment, marketplace connectors and cross-channel reporting.

### 17.6 Security and consistency controls

- Apply server-side authorization and validation to every customer, branch, warehouse, product, address, price, promotion and fulfillment identifier.
- Never treat hidden fields, browser-calculated totals, browser redirects or client-reported stock as authoritative.
- Use atomic stock reservations, idempotent checkout/payment/provider callbacks and controlled reservation expiry.
- Preserve immutable snapshots for order price, tax, customer address and selected branch at the appropriate business event.
- Keep order status, payment status, sale status, reservation status and delivery status separate but consistently linked.
- Apply least-privilege access to customer data, staff tools, warehouse detail and private delivery/payment evidence.
- Audit acceptance, rejection, allocation, substitutions, picking, packing, cancellation, refunds, dispatch and exception resolution.

See Journey S in the end-to-end product journey for customer and staff workflows and acceptance tests. ENH-325 remains planned until the relevant architecture, code, automated tests, provider validation and user workflows are complete.


### 17.7 Online Order Management work queue and operating role

The initial release uses online submission for both regular and bulk customer orders. Phone ordering is not a required channel. Staff process orders through a dedicated, branch-scoped Online Order Management queue rather than maintaining separate order records or inbox-based workflows.

Define an **Online Order Staff / Online Order Processor** permission profile using the existing employee identity, role and permission framework. It is a work responsibility, not a new authentication domain. Managers may receive the same permissions. The profile should grant only the actions needed to review and process orders; it must not implicitly grant stock adjustments, payment-proof verification, refunds, financial approvals or unrestricted customer-data access.

Queue capabilities:
- Branch-scoped new, awaiting-review, awaiting-customer-approval, confirmed, preparing, ready, dispatch/pickup and exception views.
- Assignment to an authorized processor, age/SLA indicators, regular/bulk classification and manager oversight.
- Review of customer, address, items, quantities, unit conversions, price/tax/promotion snapshots, payment state and fulfillment request.
- Accept/reject with reason, clarification request, quotation/revision, customer approval capture and controlled state transitions.
- Pick/pack instructions, actual quantities, shortages, customer-approved substitutions and readiness handoff.
- Customer notifications, delivery coordination through ENH-324, pickup readiness and exception resolution.
- Immutable actor/time/status history and audit events.

The queue is an operational interface over the central order records; it is not a second order database. Store assignment and module permission are independent checks. Every submitted branch/order/warehouse identifier must be validated server-side.

### 17.8 Regular and bulk order policies

Provide two customer experiences over the same catalog and Order Management foundation:

- **Regular Order:** A conventional branch-specific cart and checkout for everyday purchases. Use the configured standard acceptance/reservation policy and the regular preparation estimate.
- **Bulk Order:** A dedicated page for customers buying replenishment quantities for a small retail business. Support multi-line quantity entry, product SKU/barcode search, defined unit-of-measure conversions (piece/pack/box/case/sack where configured), optional validated CSV template upload, indicative availability, eligible business pricing, and a staff-reviewed quotation/confirmation workflow. Saved lists and one-click reorder may follow later.

Bulk-order safeguards:
1. Submission creates an awaiting-review request/quotation; it is not a completed sale and does not guarantee stock or final price.
2. The processor validates customer pricing eligibility, units/conversions, requested quantities, default-selling-location availability, preparation capacity, delivery constraints and any minimum order rules.
3. Material changes to quantities, price, fees, branch or timing require a revised proposal and customer acceptance.
4. Recheck stock and atomically reserve from the designated default selling location only after the order and quotation are accepted/confirmed. Use reservation expiry and controlled release. Do not hold scarce stock indefinitely while a quotation awaits customer response.
5. If the request cannot be fulfilled, offer an explicit revised quantity, later fulfillment date, another eligible branch (with customer approval) or cancellation. Never silently substitute.
6. A 1–2 business-day bulk preparation estimate may be used as an initial configurable planning range, but must not be hard-coded or guaranteed. The branch's operating hours, workload, item mix, cut-off times and delivery capacity determine the confirmed promise.
7. The same order, inventory, sales, payment and delivery domain boundaries apply to bulk orders. Do not create separate bulk inventory, sale or payment ledgers.

### 17.9 Order status, service levels and notifications

Model internal workflow states separately from customer-facing summaries and from payment/reservation/delivery states. At minimum, support awaiting review, awaiting customer approval, confirmed, preparing, ready, dispatched/out for delivery, ready for pickup, completed, rejected/cancelled and exception handling. Exact transition graph, cancellation cutoff and sale-posting event must be specified before implementation.

Track review and preparation elapsed time by branch/order type. Use configurable operational targets and escalation indicators, not unsupported guarantees. Send customer notifications for submission, quotation/revision, confirmation, preparation/readiness, dispatch, delay, pickup availability, completion and cancellation. Notification failure must be retried/audited without mutating the underlying order or payment state.

### 17.10 Implementation dependencies and release gates

- Customer storefront and branch selection must be in place before customer orders can be submitted.
- Default-selling-location availability and atomic reservations must be verified before the system confirms stock.
- ENH-322 store assignments and permissions are required for staff queue scoping.
- ENH-324 provides dispatch/delivery records and provider coordination; Order Management must not duplicate them.
- Product unit conversions and variant packaging must be reliable before case/box/sack bulk ordering or CSV imports are enabled.
- Customer-specific/wholesale pricing eligibility and quotation rules require explicit product approval before promising wholesale rates.
- Branch preparation capacity, bulk lead-time policy, cancellation/return rules and the precise event that posts a sale must be defined before implementation.
- Initial release should support one fulfillment branch per order; multi-branch split fulfillment is deferred.
- Test normal, bulk, stale-stock, concurrent reservation, quotation expiry, customer rejection, partial pick, approved substitution, delayed preparation, courier unavailable, pickup and notification failure scenarios.

See Journey S in the end-to-end guide for customer/staff stories and acceptance criteria.


## 18. Tenant Customization, Branding & Extension Framework (ENH-326)

### 18.1 Product principle

Adopt the principle **one core platform, multiple business experiences**. The shared platform should support tenant-specific presentation and approved business variations without creating and maintaining a separate application codebase for every subscribing customer.

Customization is a product capability and a potential paid service, but it must not weaken tenant isolation, authorization, data integrity, auditability, upgradeability or operational reliability.

### 18.2 Customization tiers

1. **Self-service configuration (included according to plan):** business logo and branding, supported colors/theme options, receipt and storefront presentation, dashboard widgets, table/column preferences, permitted module settings and other safe tenant-level preferences.
2. **Paid configuration and extensions:** additional report layouts, supported custom fields, configurable approval/workflow variations, specialized POS or storefront presentation, and integrations implemented through approved extension points.
3. **Enterprise customization:** larger industry-specific workflows, complex integrations, substantial UI experiences or dedicated infrastructure/deployments, subject to technical review, quotation, support and maintenance terms.

Subscription plans may control access to features and configuration limits, but plan entitlements must never replace server-side permission checks.

### 18.3 Architecture capabilities

Design for these capabilities progressively:

- **Tenant settings and branding:** store configuration against the correct BusinessEntity/tenant, with explicit inheritance rules where branch-level overrides are supported.
- **UI configuration:** supported themes, dashboard composition, visible widgets, table columns and page preferences. Keep core navigation, security controls and critical transaction steps consistent and accessible.
- **Feature entitlements and flags:** distinguish platform capabilities, subscription entitlements, tenant enablement and individual user permissions. A feature is usable only when all required conditions are satisfied.
- **Custom fields:** typed, validated, permission-aware fields with defined ownership, indexing/reporting behavior, retention and export rules. Avoid uncontrolled schema changes per customer.
- **Workflow configuration:** allow only documented, validated variations of supported state transitions. Never permit tenant settings to skip required approvals, payment verification, stock reservation, audit events or compliance controls.
- **Extension points and adapters:** expose stable, versioned interfaces for approved integrations and extensions rather than requiring edits to unrelated core modules.
- **Audit and lifecycle management:** record who requested, approved, configured, activated, changed or disabled tenant customizations, including version and effective date.

### 18.4 Extension security and governance

Do not execute arbitrary customer-uploaded Python, Django applications, SQL or JavaScript inside the shared SaaS application. Customer-specific extensions must be developed or reviewed through a controlled process and must:

- Declare the capabilities, data scopes and permissions they require.
- Enforce tenant context and least-privilege access on every operation.
- Use approved APIs/events and avoid direct mutation of protected core records.
- Be tested for authorization, tenant isolation, data integrity, performance and failure recovery.
- Declare supported platform/API versions and have a compatibility/deprecation policy.
- Be explicitly approved and activated for the intended tenant.
- Produce auditable activation, configuration, execution and failure records where applicable.
- Be disableable without corrupting core business records or blocking essential operations.

An extension must not be able to grant its users permissions they do not otherwise possess.

### 18.5 Customer request and commercial process

Use a controlled request lifecycle:

1. Capture the customer's business problem and expected outcome.
2. Evaluate whether an existing setting, plan feature or reusable product enhancement already solves it.
3. Decide whether the requirement belongs in the shared product, a tenant configuration, a paid extension/professional-services engagement or a dedicated enterprise deployment.
4. Provide an agreed scope, acceptance criteria, price, delivery estimate, ownership/licensing terms, support obligations and recurring maintenance costs where applicable.
5. Develop and test in a non-production environment, obtain customer acceptance, then activate for the intended tenant.
6. Record versions, changes, support status and deactivation/exit arrangements.

Prefer adding broadly useful capabilities to the shared product when they fit its direction. Do not promise unlimited customization or commit to one-off changes that create unsafe forks.

### 18.6 Commercial, deployment and data boundaries

- The standard offer is a shared multi-tenant SaaS platform with tenant-isolated data and configurable experiences.
- Platform-provided subdomains should be the initial domain option; customer-owned custom domains may be supported through verified tenant-domain mapping, ownership validation, TLS and safe routing.
- Dedicated deployments or isolated infrastructure may be offered as a separately priced enterprise option after operational and security requirements are defined.
- Define ownership and permitted reuse of custom development, ongoing maintenance, subscription cancellation effects, extension deactivation and customer data export before accepting paid work.
- Never delete tenant data immediately because a subscription expires. Apply a documented grace, suspension, recovery, retention and export policy.

### 18.7 Implementation sequence and release gates

Do not build a general-purpose plugin marketplace or arbitrary extension runtime in the initial release. Implement incrementally:

1. Establish reliable tenant boundaries and tenant-scoped settings.
2. Add safe branding and basic appearance preferences.
3. Add configurable dashboards and supported page/table preferences.
4. Add subscription entitlements and feature flags with server-side enforcement.
5. Add carefully scoped custom fields and workflow configuration where justified by real customer needs.
6. Introduce versioned extension APIs/adapters and an approval lifecycle.
7. Consider a marketplace or more advanced extension ecosystem only after governance, support and security operations are mature.

Acceptance tests must verify that one tenant cannot read or change another tenant's settings, branding, custom fields, extension configuration or data; disabling a feature cannot be bypassed by direct requests; extensions cannot exceed granted permissions; and core workflows remain valid when customizations are absent, changed or disabled.

ENH-326 is a planned architectural requirement, not a claim that these capabilities are already implemented.


## 19. SaaS Platform Architecture, Process Flows and UI/UX Wireframes (ENH-327)

The agreed target is a multi-tenant retail SaaS platform: one shared application and codebase, isolated BusinessEntity tenant workspaces, Store Owner administration limited to their own tenant, platform administration kept separate, subscription entitlements, optional customer-owned domains, and controlled tenant customization. A dedicated enterprise deployment may be offered later.

The full logical architecture, tenant and role boundaries, Mermaid architecture/process diagrams, subscription and domain lifecycle, POS/purchasing/online-order/delivery/customization flows, low-fidelity desktop/mobile wireframes, UX standards, non-functional requirements, phased implementation dependencies, acceptance checklist and future role-based user-manual outline are documented in [SaaS Platform Architecture, Process Flows & UI/UX Wireframes](SAAS_PLATFORM_ARCHITECTURE_PROCESS_FLOWS_AND_UI_WIREFRAMES.md).

**Status:** Target design and documentation only. SaaS tenant provisioning, subscription billing, domain routing, tenant customization and the illustrated screens are not claimed as implemented. Follow the enhancement backlog and verify each implementation phase with tests and UI review. User manuals must be updated from the actual released interface, not from conceptual wireframes.
