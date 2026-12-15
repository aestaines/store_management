# End-to-End Product Journey and User Story Blueprint

> **Document type:** Product requirements, business analysis, user journey, UX and QA reference  
> **Product:** Store Management System — Philippine Retail POS and Multi-Branch Operations  
> **Repository:** `aestaines/store_management`  
> **Baseline:** GitHub `master` documentation reviewed 16 December 2026  
> **Status:** Initial baseline for validation; this is a target product guide, not a claim that every screen or workflow is implemented.
>
> This document complements the Project Architecture and Development Roadmap, Enhancement Backlog, POS Workspace and User Guide, invoice design documents, and module-specific guides. Where implementation differs from this target journey, record the gap and track it in the backlog rather than silently treating planned behavior as shipped.

## 1. Product vision

Deliver a dependable, understandable, commercially usable store-management and POS system for Philippine retailers, from a single small shop to a multi-branch operation. The product should help a business configure its legal and operational identity, manage products and stock, purchase from suppliers, sell through POS, handle payments and returns, control expenses, and understand business performance.

The system must be usable by small retail operators without requiring enterprise-level complexity, while retaining the controls needed by growing businesses with multiple branches, warehouses, terminals, staff and finance users.

### 1.1 Product outcomes

- A business can be onboarded without confusing taxpayer identity, branch identity, warehouse and POS terminal.
- Each staff member sees only the stores and information they are authorized to access.
- Staff can complete daily work with clear, predictable screens and minimal duplicate data entry.
- Stock, sales, purchasing, payments and returns reconcile to traceable records.
- Owners and managers can understand performance and investigate exceptions.
- Sensitive data, payment proofs, cost prices, customer information and financial reports are protected.
- Compliance-related configuration is explicit, auditable and validated; the application does not claim certification or legal compliance without evidence.

### 1.2 Target operating environments

The product direction includes both small single-store retailers and growing multi-branch retailers, and the deployment discussion has included hosted and customer-managed deployment. The final commercial packaging, tenant provisioning model, subscription/billing model, and responsibility split for hosted versus self-hosted operations remain decisions to validate. Do not assume that public self-service SaaS signup, mandatory subscriptions, or a specific payment provider is already approved.

## 2. Actors and personas

| Actor | Primary goals | Typical capabilities |
|---|---|---|
| Visitor / prospective customer | Understand the product and decide whether to inquire, trial or purchase | Public landing pages, product information, contact or inquiry |
| Business Owner / Account Owner | Set up the business, branches, users, controls and review performance | Business settings, store setup, role management, reports and operational oversight |
| Super Administrator | Operate and support the application at system level | Authorized global administration, support and configuration |
| Store Manager | Run assigned branch operations and supervise staff | Catalog, inventory, purchasing, approvals, sales visibility, returns, expenses and reports according to permissions |
| Cashier | Process customer purchases accurately and quickly | POS terminal session, cart, payments, receipts, customer lookup and permitted returns |
| Inventory Staff | Maintain stock accuracy | Product lookup, receiving support, movements, counts, adjustments and transfers as authorized |
| Purchasing Staff | Procure goods and manage supplier transactions | Suppliers, purchase orders, approvals where granted, receiving and supplier balances |
| Accountant / Finance Staff | Reconcile and report financial activity | Sales, payments, expenses, payables and financial reports according to permissions |
| Customer | Purchase goods and optionally participate in loyalty/self-service features | In-store purchase; future portal and loyalty functions only when implemented |
| Compliance reviewer / authorized approver | Review taxpayer, branch, permit and invoice configuration | Restricted review/verification actions where explicitly assigned |

Roles are starting profiles, not a substitute for permissions. The application must evaluate both module permission and store access. A role label alone must not grant access to records outside the user's authorized stores.

## 3. End-to-end journey map

```mermaid
flowchart TD
    A[Public landing page] --> B{Interested in the product?}
    B -->|No| A
    B -->|Yes| C[Inquiry / trial / approved registration path]
    C --> D[Account and business onboarding]
    D --> E[Login and account security]
    E --> F[Business and taxpayer identity]
    F --> G[Stores and branches]
    G --> H[Warehouses and locations]
    H --> I[POS terminals and invoice configuration]
    I --> J[Users, roles and store assignments]
    J --> K[Initial data setup]
    K --> L[Operational dashboard]
    L --> M[Catalog and pricing]
    M --> N[Suppliers and purchasing]
    N --> O[Receiving and inventory]
    O --> P[POS sales and payments]
    P --> Q[Returns, refunds and reconciliation]
    Q --> R[Expenses and promotions]
    R --> S[Reports and audit review]
    S --> T[Ongoing administration and support]
```

The sequence is a logical onboarding journey, not a requirement that every customer must finish every configuration screen before using any feature. The application should show setup progress and explain which missing configuration blocks a particular operation. For example, POS requires a valid primary store, eligible warehouse, registered terminal and applicable invoice configuration; viewing the catalog does not necessarily require invoice-series activation.

## 4. Journey A — Public website and landing page

**Status:** Product requirement / UX design to validate against current public routes. Do not assume the marketing website is already implemented.

### 4.1 Visitor story

**As a** prospective retailer, **I want** to understand what the system does, who it is for, how it can be deployed, and how to contact the provider, **so that** I can decide whether it fits my business.

### 4.2 Recommended information architecture

1. **Home**
   - Clear value proposition for retail store management and POS.
   - Brief explanation of inventory, purchasing, sales, payments and reporting.
   - Product screenshots or demonstrations sourced from the actual application.
   - Primary call to action: request a demo / contact sales / start an approved onboarding path (final CTA depends on commercial model).
2. **Features**
   - POS and checkout.
   - Product catalog and pricing.
   - Inventory, warehouses, batches and expiry.
   - Purchasing and suppliers.
   - Customers, promotions and returns.
   - Expenses, reports and audit history.
   - Multi-store operations and staff permissions.
3. **Who it serves**
   - Sari-sari and small retail shops.
   - Grocery and convenience stores.
   - General merchandise and multi-branch retailers.
   - Restaurant/mixed business types only to the extent supported by verified product workflows.
4. **How it works**
   - Configure business and branches.
   - Add products and suppliers.
   - Receive stock.
   - Sell through POS.
   - Review reports.
5. **Pricing / Plans** — only after commercial packaging, support limits, deployment model and billing terms are approved. Never publish invented prices or feature entitlements.
6. **Security and data handling**
   - Explain role-based access, store scoping, private documents/payment proofs and backup/security practices only to the extent verified.
7. **FAQ / Help**
   - Supported devices, barcode scanners, receipt printing, payment recording versus payment processing, migration and support.
8. **Contact / Demo / Inquiry**
   - Collect only necessary contact details.
   - Show privacy notice and consent where required.
9. **Login**
   - Existing customers/staff enter the authenticated application.

### 4.3 Landing-page acceptance criteria

- Visitor can identify the product purpose and target customer in the first screen.
- Navigation works on desktop and mobile.
- All feature claims match implemented or clearly labeled planned functionality.
- CTA leads to a real, maintained destination.
- Contact forms validate input, protect against spam and record consent/notice as required.
- No sensitive application data is exposed publicly.
- Accessibility: keyboard navigation, visible focus, readable contrast, semantic headings, labels and alt text.
- Performance: optimize images and avoid unnecessary scripts.
- Public pages must not expose internal admin, demo credentials, private documents or customer records.

## 5. Journey B — Inquiry, registration and account onboarding

**Status:** Commercial workflow to validate. Existing account creation and staff management must be distinguished from prospective-customer registration.

### 5.1 Business onboarding story

**As a** business owner, **I want** a controlled way to request access and establish my business identity, **so that** my store environment is created under the correct ownership and legal entity.

### 5.2 Target flow

1. Visitor selects the approved inquiry/demo/registration action.
2. Application collects the minimum contact and business information required for that path.
3. If self-service provisioning is approved, verify email and any required contact channel before activating access.
4. If assisted provisioning is the chosen model, create an inquiry/request for an authorized administrator to review.
5. Establish the BusinessEntity (taxpayer/legal business identity) separately from Store records.
6. Create or invite the initial owner account under a verified, authorized process.
7. Record acceptance of applicable terms and privacy notice/version.
8. Direct the owner to first-time setup.
9. Show onboarding progress and outstanding required tasks.

### 5.3 Account lifecycle

Define and test the states before implementing a self-service flow:

- Pending invitation / pending verification.
- Active.
- Suspended / locked according to security policy.
- Deactivated.
- Password reset required / password expired only if policy requires it.

Account deactivation must not delete historical sales, approvals or audit records. Re-invitation and email changes require identity-safe verification. Never expose whether an arbitrary email address has an account through password-recovery messages.

### 5.4 Onboarding acceptance criteria

- An owner cannot claim an existing BusinessEntity or branch without authorized verification.
- Duplicate email, invalid input and expired invitation paths are handled safely.
- Initial owner privileges are limited to the intended business scope.
- Onboarding is resumable after interruption.
- Required and optional setup tasks are clearly distinguished.
- User creation, invitation, activation and ownership changes are audited.
- If public self-registration is not approved, the UI must not imply that anyone can create a production tenant.

## 6. Journey C — Login, authentication and first session

**As a** registered user, **I want** secure access to the correct business workspace, **so that** I can perform only the work assigned to me.

### 6.1 Login journey

1. Open the application URL.
2. See the sign-in page with username/email identifier according to the implemented authentication configuration.
3. Submit credentials.
4. On success, create the authenticated session and record login activity according to policy.
5. Resolve the user's active account, role permissions and assigned store access.
6. Route the user to the appropriate landing dashboard or required setup/POS gate.
7. Show navigation items only when relevant and authorized; every URL and action still requires server-side authorization.
8. On logout, invalidate the session and release/expire session-bound resources according to their own rules.

### 6.2 Related flows

- Forgot password / reset token.
- Invalid credentials and throttling/lockout.
- Inactive or suspended account.
- Session timeout and reauthentication.
- Concurrent browser sessions.
- Permission denied and not-found behavior without leaking protected record existence.
- Login history and security/audit review for authorized administrators.

### 6.3 Authentication acceptance criteria

- Passwords are never stored in plaintext.
- CSRF protection remains enabled for state-changing forms.
- Authentication errors do not reveal whether a username/email exists.
- Password reset tokens are single-use, time-limited and invalidated after use.
- Session cookies use secure settings appropriate to HTTPS deployment.
- Every protected view validates authentication and authorization server-side.
- Account/store changes take effect safely in active sessions; stale POS terminal leases cannot authorize checkout.
- All HTML forms submitting POST or other state-changing requests include Django `{% csrf_token %}`.

## 7. Journey D — First-time business setup wizard

The owner or authorized administrator completes setup in a guided sequence. Provide progress, save-and-continue, clear validation and contextual help. Do not create duplicate records when the user returns to a completed step.

### 7.1 Setup sequence

| Step | Setup area | Main information | Completion condition |
|---|---|---|---|
| 1 | Business / taxpayer identity | Registered name, business name, TIN and registered address where applicable, tax profile and supporting evidence | Required identity data validated; verification state clearly shown |
| 2 | Store / branch registration | Branch name/code, address, branch identity and supporting evidence | At least one active store configured |
| 3 | Warehouse / stock locations | Warehouse name/code, store ownership, active/default flags and location purpose | At least one usable warehouse for each operating store |
| 4 | POS terminal registration | Terminal name/code, store association, device identifiers where applicable, active status | At least one eligible terminal for each POS-operating store |
| 5 | Regulatory approvals and invoice series | Applicable approvals, authorized series/range, validity/status and supporting references | Required taxpayer-specific configuration verified before official issuance |
| 6 | Users and roles | Owner, managers, cashiers, inventory, purchasing and finance users | Required users and permissions assigned |
| 7 | Store access assignments | One or more explicit stores per user and one primary POS store for POS users | Every POS user has a valid primary active assignment |
| 8 | Catalog foundation | Units, categories, subcategories, brands, products, variants, barcodes and tax/expiry flags | Minimum sellable catalog exists |
| 9 | Suppliers and opening stock | Suppliers, opening balances/stock and batch data where tracked | Opening data reviewed and posted through approved services |
| 10 | Business preferences | Currency, timezone, VAT settings, receipt policy and payment-proof requirement | Settings saved and reviewed |
| 11 | Readiness review | Summary of incomplete configuration and warnings | Owner explicitly acknowledges readiness |

### 7.2 Identity boundaries

- BusinessEntity = registered taxpayer/legal business identity.
- Store = branch / registered business location.
- Warehouse = stock location inside a store.
- POSTerminal = POS machine/register associated with a store.
- Invoice series and regulatory approvals belong to the appropriate taxpayer/branch/terminal scope based on actual applicable documents.
- Do not duplicate a taxpayer as a separate business entity merely because it has multiple branches.
- Registration evidence is not the same as operational permits/licenses.
- A permit expiry must not automatically deactivate a branch or alter registration verification unless a separately approved rule explicitly says so.

### 7.3 Setup UX rules

- Use a clear setup progress indicator.
- Show why a step is required and what it unlocks.
- Support save-and-resume.
- Separate required, optional and conditional fields.
- Avoid asking for legal identifiers not applicable to the business.
- Never invent regulatory values or default official invoice ranges.
- Use private storage for registration and regulatory documents.
- Explain that uploaded evidence does not itself constitute verification.
- Use audit records for verification and high-impact configuration changes.

## 8. Journey E — User, role and store access administration

**Related design:** ENH-322.

### 8.1 Administrator story

**As an** authorized owner/administrator, **I want** to create staff accounts, assign roles and assign one or more stores, **so that** each staff member can work in the correct branches with the correct permissions.

### 8.2 Required workflow

1. Open User Management.
2. Create or invite a user with unique normalized email and required identity details.
3. Assign a role/group and review effective permissions.
4. Assign one or more active stores.
5. If the user can operate POS, designate exactly one active assigned store as primary.
6. Save and review the resulting access summary.
7. For a reliever, manager changes the assignment/primary store before duty; initial release may use manual changes rather than scheduling.
8. On transfer/deactivation, revoke or update assignments safely and invalidate inappropriate active access/leases.
9. Preserve all historical records under their original operating store.
10. Record before/after assignment and primary-store details in audit history.

### 8.3 Security invariant

**Store assignment determines where a user may operate; module permissions determine what the user may do there.**

- No assignment must never imply unrestricted access.
- A user with manage-settings permission is not automatically authorized for every store.
- Super Administrator / Store Owner cross-store access must be explicit and deliberate.
- POS still requires a valid primary store even for elevated users who operate POS.
- Cashiers cannot freely switch the POS store.
- The terminal must belong to the primary POS store.
- Inventory/purchasing may offer a store selector only among the user's authorized stores.
- Warehouse selection is dependent on and constrained by the selected authorized store.
- Stock transfers require authorization for both source and destination.

## 9. Journey F — Daily dashboard and navigation

After login, the dashboard should answer: **What needs my attention today?**

### 9.1 Role-aware dashboard

| Role | Relevant dashboard information |
|---|---|
| Owner | Sales overview, branch comparison, inventory alerts, purchasing status, expenses, profitability summaries and unresolved approvals |
| Store Manager | Assigned-store sales, low stock, expiry, receiving, pending approvals, returns and cashier activity |
| Cashier | POS entry, current terminal/session state and permitted cashier tasks |
| Inventory Staff | Stock alerts, pending receiving/counts/transfers and inventory tasks |
| Purchasing Staff | Open purchase orders, pending approvals, expected deliveries and supplier issues |
| Accountant / Finance | Sales reconciliation, payment summaries, expenses, supplier balances and finance reports |
| Super Administrator | System health/administration information only as required; avoid exposing unnecessary business financial details |

### 9.2 Dashboard UX rules

- Each card links to the relevant authorized detail page.
- KPI definitions and date ranges are explicit.
- Empty states explain what action creates data.
- Avoid misleading totals across stores the user cannot access.
- Dashboard summaries must reconcile to underlying records and use permission-aware querysets.
- Do not display cost, margin or finance metrics to users without permission.

## 10. Journey G — Catalog and product lifecycle

**Primary users:** Owner, Store Manager, Inventory Staff, Purchasing Staff (permission dependent).

### 10.1 Product lifecycle

1. Configure units and conversion rules.
2. Configure categories and subcategories.
3. Configure brands where relevant.
4. Create product identity.
5. Create one or more variants/SKUs.
6. Assign barcode(s), purchase/selling units and conversion.
7. Set selling price and cost according to permissions.
8. Set tax type, expiry/batch tracking and statutory discount eligibility flags as applicable.
9. Upload product image where useful.
10. Activate product after required validation.
11. Update price/status with audit history.
12. Archive or restore rather than deleting records referenced by historical transactions.

### 10.2 Important business rules

- Product is catalog identity; ProductVariant is the sellable SKU.
- Stock is maintained in base units; conversions must be explicit.
- Variant barcode/SKU must resolve unambiguously.
- Cost price is hidden from unauthorized roles.
- Server-side POS prices and totals are authoritative.
- Category/subcategory and brand filters preserve selections through sorting and pagination.
- Product tax classification must be valid; unclassified tax data must not be silently treated as a valid tax category.
- Expired batches must not be sold; FEFO allocation applies where batch tracking is enabled.

### 10.3 Acceptance criteria

- Duplicate SKU/barcode rules are enforced.
- Unit conversions reject invalid or missing conversion paths.
- Inactive products/variants cannot be sold.
- Price and cost changes are permission-gated and audited.
- Product archive does not erase historical sale/stock references.
- Search, filters, sorting, pagination and exports preserve authorized scope.

## 11. Journey H — Suppliers and purchasing

**Primary users:** Purchasing Staff, Store Manager, Owner, Accountant/Finance (permissions vary).

### 11.1 Supplier lifecycle

1. Create supplier profile and contact details.
2. Capture TIN/terms only when needed and appropriately protected.
3. Maintain supplier-product/catalogue references where supported.
4. Review purchase history and balances.
5. Deactivate supplier without deleting historical purchase records.

### 11.2 Purchase workflow

1. Select an authorized store and delivery warehouse.
2. Select supplier.
3. Create draft purchase order with product variants, quantities, units, costs and expected delivery.
4. Submit for approval if approval is required by policy.
5. Authorized approver reviews and approves/rejects with reason.
6. Receive all or part of the delivery.
7. Record actual quantities, discrepancies, batch/expiry details and supporting documents.
8. Post goods receipt; only then increase stock.
9. Record supplier payment/credit according to supported workflow.
10. Process purchase return/adjustment when applicable.
11. Reconcile supplier balance and purchase history.

### 11.3 Purchasing acceptance criteria

- Draft, pending approval, approved, partially received, fully received and cancelled states are consistent.
- Only authorized users can approve.
- Stock does not increase merely because a purchase order is created or approved.
- Receipt is idempotent and transaction-safe.
- Warehouse belongs to the selected authorized store.
- Partial receiving and variance are traceable.
- Cost updates follow the documented moving-average method.
- Supplier balance reconciles to receipts, payments and returns.

## 12. Journey I — Inventory and warehouse operations

**Primary users:** Inventory Staff, Store Manager, Owner.

### 12.1 Inventory workspace

Provide consistent store → warehouse selection across:
- Stock overview.
- Stock movements.
- Stock adjustments.
- Stock transfers.
- Physical stock counts.
- Batch and expiry monitoring.
- Inventory valuation.
- Inventory reports and exports.

### 12.2 Stock lifecycle

1. Receive goods from a posted purchase receipt or approved opening-stock workflow.
2. Record batch/expiry details where required.
3. View available/on-hand/reserved quantities with clear definitions.
4. Investigate movement history.
5. Create a stock adjustment with reason and supporting reference.
6. Submit/approve adjustments according to permission policy.
7. Conduct physical count using a defined snapshot and reconciliation workflow.
8. Resolve variance through controlled adjustment.
9. Transfer stock between authorized stores/warehouses.
10. Monitor low stock, out-of-stock and expiry.
11. Export filtered results without bypassing access controls.

### 12.3 Inventory invariants

- Every stock mutation uses the inventory service and creates a corresponding movement ledger record.
- Stock balance must reconcile with ledger movements and reservations.
- Held sales reserve stock; releasing/cancelling a hold restores availability correctly.
- Negative stock is permitted only where the store setting explicitly allows it.
- FEFO allocation uses earliest-expiring eligible batch first; expired batches are excluded from sales.
- Stock transfers record source, destination, actor, quantities, statuses and movement references.
- A transfer requires access to both ends.
- Physical counts must prevent inconsistent double-posting and preserve the counted snapshot.
- Available quantity, reserved quantity and physical/on-hand quantity must be clearly distinguished in the UI.
- Warehouse IDs submitted directly must be checked against the selected authorized store.

## 13. Journey J — Customers, checkout identity and loyalty

**Primary users:** Cashier, Store Manager, Owner; future customer self-service users.

### 13.1 Customer workflow

1. Search for an existing customer using an approved identifier.
2. Create a customer only when needed; support guest purchases where appropriate.
3. Collect only necessary contact and tax/discount eligibility information.
4. Protect personal and statutory identifiers.
5. Apply eligible customer data to checkout only after validation.
6. Review purchase/return history only with appropriate permission.
7. Future loyalty membership links to a ledger, not a manually overwritten points total.

### 13.2 Future customer portal and loyalty

ENH-299 to ENH-304 are future capabilities:
- Customer self-registration/profile management.
- Privacy notice and consent records.
- Physical/digital membership identifier.
- Points ledger and reversal rules.
- POS membership lookup and receipt integration.
- Customer self-service points/history/preferences.

Do not make portal registration mandatory for ordinary in-store purchases. Separate optional marketing consent from processing necessary to provide an account or loyalty service.

## 14. Journey K — POS cashier workflow

**Primary users:** Cashier, Store Manager and Owner only when authorized and assigned a primary POS store.

### 14.1 Start POS

1. User signs in.
2. User opens POS.
3. Application resolves the user's active primary POS store; no global-default or first-active-store fallback.
4. Application validates active warehouse and terminal options for that store.
5. User selects an available terminal on the dedicated terminal gate.
6. Server atomically acquires the session-bound terminal lease.
7. POS workspace opens and displays terminal/store context.
8. If no primary store, no eligible terminal or lease conflict exists, block checkout and show actionable guidance.

### 14.2 Build cart

1. Scan barcode or search by All fields, SKU, product name, barcode, brand or category.
2. Confirm item, unit, price and stock.
3. Add item to cart.
4. Update quantity using permitted unit conversion.
5. Server validates product activity, pricing, discount eligibility, stock and branch scope.
6. Display subtotal, discounts, tax and total as a preview of authoritative server calculations.
7. Handle batch allocation and stock reservation rules.

### 14.3 Discount and tax review

- Compare eligible promotion, manual discount and BNPC according to existing non-stacking rules.
- Manual discounts require the dedicated permission.
- Promotion selection is retail-only unless separately approved.
- Apply Senior Citizen/PWD statutory discounts only after the applicable legal and business rules, identity/evidence, limits, VAT treatment and invoice annotation are implemented and validated.
- VATable, VAT-exempt and zero-rated sales must be distinguished.
- Do not claim statutory discount or tax compliance based solely on a customer eligibility flag.

### 14.4 Payment and checkout

1. Choose cash, card, GCash, Maya or bank transfer as supported payment-recording methods.
2. Support split payments with each component amount recorded separately.
3. For digital payment components, collect reference and separate proof where the store requires it.
4. Proof upload success is not payment verification or payment approval.
5. Reconcile tendered amounts, amount due and change.
6. Checkout uses server-calculated totals and idempotency.
7. For future physical card-terminal integration, POS sends the exact amount to a verified provider adapter and only provider-confirmed approval satisfies the card component.
8. Commit sale, stock consumption, payment and related ledger records atomically.
9. Display completion and printable receipt/invoice according to the actual issuance status.

### 14.5 Holds, returns and receipts

- Held sales reserve stock and can be resumed by authorized users within the correct store context.
- Checkout failure must not leave partial payment or stock mutations.
- Returns reference original sale/invoice and prevent over-return after prior returns.
- Good returned items may be restocked into appropriate batches; damaged items are refunded without restocking.
- Refund amount follows the actual amount paid.
- Reprints must be clearly marked and must not allocate a new official invoice number.
- Issued legal documents must not be silently edited or deleted.

### 14.6 Terminal lease rules

- Lease belongs to authenticated user and exact browser session.
- A second browser cannot reuse the same terminal lease.
- Heartbeat, expiry, release, reconnect and switching are server-authoritative.
- Terminal lease, cashier shift and business-day close are distinct.
- If ownership cannot be confirmed, disable sales actions and require recovery/reacquisition.
- A terminal registered to a different store from the user's primary POS store must be rejected.

## 15. Journey L — Payment proof verification and payment reconciliation

**Primary users:** Authorized verifier, Owner, Finance Staff; uploader is usually cashier.

1. Cashier completes checkout with required proof attached to each digital payment component.
2. Proof remains private and linked to the correct payment/sale/store.
3. Authorized verifier opens the pending proof queue.
4. Reviewer inspects the image/reference and compares against external payment evidence.
5. Reviewer approves or rejects with reason where supported.
6. System records verifier, timestamp, status and audit history.
7. Finance reconciles actual settlement independently; proof approval is not equivalent to bank settlement.
8. Rejected or disputed payment follows a controlled resolution path without silently rewriting the sale.

Acceptance: users without verification permission cannot view private proof images; cross-store restrictions apply; uploaded files are validated and private; replacement/removal and review are audited.

## 16. Journey M — Promotions and discount management

**Primary users:** Owner and Store Manager; cashier view/use according to POS rules.

1. Authorized user creates promotion with name, products, discount structure, dates and store scope.
2. Validate date range and overlapping coverage.
3. Show warnings for products already covered by another promotion.
4. Save as scheduled/inactive/active according to workflow.
5. Activate/deactivate with confirmation and audit event.
6. POS evaluates eligible promotion without stacking with other discount choices.
7. Reports show transaction count, quantity, returns, discounts granted and sales generated.
8. Exports respect filters and access scope.

Acceptance: cashier is view/use only where allowed; global/shared promotion ownership restrictions are preserved; expired or inactive promotions are not applied; reporting reconciles to sales lines.

## 17. Journey N — Expenses and cash accountability

**Primary users:** Store Manager, Owner, Accountant/Finance.

### 17.1 Expense workflow

1. Select authorized store.
2. Select expense category.
3. Enter date, payee/reference, amount, payment method and description.
4. Attach receipt/evidence where supported.
5. Submit for approval if policy requires.
6. Authorized user approves/rejects.
7. Record payment and audit event.
8. Include in store-period expense reports.

### 17.2 Cashier accountability

Planned/required workflows include:
- Shift opening and opening float.
- Cash-in/cash-out with reason and approval.
- X-Reading as non-blocking snapshot of completed transactions only.
- Shift handover and expected-versus-counted cash.
- Z-Reading as controlled end-of-business-day closing for the applicable terminal/sales-operation scope.
- Authorized correction/reopening and reprint of historical readings without resetting counters.

X-Reading must not close POS. Z-Reading must stop new checkouts for the relevant scope, safely resolve active checkouts, and persist a consistent close. Reprints must not increment the Z-counter.

## 18. Journey O — Reports and management intelligence

**Primary users:** Owner, Store Manager, Accountant/Finance, other roles with explicit report permission.

### 18.1 Report catalogue

- Sales summary and detailed sales.
- Sales by product/category/brand.
- Sales by cashier, terminal, store and business date.
- Returns, voids, refunds and discounts.
- Payment-method and settlement reconciliation.
- VAT/tax and statutory discount reports as applicable.
- Inventory on hand, available/reserved, movements and valuation.
- Low-stock and expiry/batch reports.
- Purchase orders, receiving, supplier balances and payable aging.
- Expenses and expense category summaries.
- Promotion performance.
- Cashier X/Z readings and cash variances.
- Audit activity.

### 18.2 Report acceptance criteria

- Every metric has a documented definition and date basis.
- Reports reconcile to source transactions/ledgers.
- Store filters show only authorized stores.
- Sensitive metrics are permission-gated.
- CSV/XLSX/PDF exports apply the same filters and authorization as the screen.
- Exported totals cover the complete filtered result set, not merely the visible page.
- Timezone and business-date boundaries are explicit.
- Reports distinguish revenue, gross profit, net profit and cash collected; cash collected is not profit.

## 19. Journey P — Settings, compliance and administration

### 19.1 Settings navigation

Maintain clear separation among:
- Business Registration.
- Store / Branch Registration.
- POS Terminal Registration.
- Warehouse / Location Registration.
- Regulatory Approvals and Invoice Series as a separate compliance area.
- User/role/store-access administration.
- Store operating preferences (tax, payments, receipt policy and other applicable settings).

### 19.2 Registration and permits

- BusinessEntity and Store/Branch can hold optional private registration evidence.
- Registration reference/number remains a separate searchable text field.
- Replacing evidence does not automatically verify or unverify the entity.
- Permit/license records are separate from registration identity and support multiple types and renewal history.
- Expired operational permits flag attention; they do not automatically deactivate a branch or reset registration verification.
- Private documents are served only through authenticated permission-checked views.

### 19.3 Invoice administration

- Distinguish internal sale reference from official invoice serial.
- Regulatory approvals and invoice series have explicit taxpayer/branch/terminal scope as supported by actual authorization.
- Track range, next number, remaining numbers, usage thresholds, renewal and exhaustion history.
- Recommended warning thresholds are 70%, 85% and 95%, configurable where agreed.
- Register and verify replacement series before activation; link old and new series.
- Never reset a series or allocate outside an authorized range.
- Exhaustion blocks only allocations using that series, not unrelated branch operations.
- Actual legal document type, authorization scope, series and BIR obligations require taxpayer-specific CPA/BIR validation.

### 19.4 Administration and support

- Role and permission management.
- User/store assignment and account lifecycle.
- Audit log search and export where authorized.
- Background/scheduled task monitoring.
- Backup, restore and incident procedures.
- Application configuration, environment and deployment health.
- Help & FAQ content based on verified workflows.
- Support access must be least-privilege, time-bound where possible and audited.

## 20. Journey Q — Help, support and issue resolution

**As a** user, **I want** contextual help and a safe way to report a problem, **so that** I can recover without guessing or exposing sensitive information.

- Searchable in-app Help & FAQ by module and role.
- Contextual help from setup and operational screens.
- Clear validation and permission messages.
- Support request includes non-sensitive diagnostics, affected module, timestamp and optional screenshot after warning users not to include passwords, payment credentials or unnecessary personal data.
- Support staff access is controlled and audited.
- Known limitations are stated accurately (for example, payment method recording is not the same as gateway processing; browser print is not direct ESC/POS printing).

## 21. Cross-cutting non-functional requirements

### Security and privacy
- Server-side authentication, permission and store checks on every protected view and action.
- CSRF protection on all state-changing forms.
- Secure password hashing and session configuration.
- Private file storage for payment proofs and registration/regulatory documents.
- Least privilege for customer identifiers, cost prices and financial reports.
- Audit critical user, permission, settings, payment, inventory, purchasing and compliance changes.
- Avoid logging secrets, passwords, full card numbers, CVV/PIN or unnecessary personal data.

### Data integrity and concurrency
- Atomic checkout, receiving, stock movement, transfer, payment and invoice allocation workflows.
- Database constraints for uniqueness and ownership invariants.
- Idempotency for retryable actions.
- Row locks / concurrency tests for shared counters and stock operations.
- Preserve historical ownership and snapshots.
- No silent deletion of legally or operationally referenced records.

### Usability and accessibility
- Consistent page headings, breadcrumbs, form groups, action hierarchy and status labels.
- Responsive desktop, tablet and mobile layouts.
- Keyboard-accessible controls and visible focus.
- Searchable selectors for large datasets.
- Helpful empty, loading, error and success states.
- Confirm destructive/high-impact actions.
- Do not rely on color alone to communicate state.
- Preserve filters and scroll context where useful.

### Performance and operations
- Pagination for large lists.
- Query optimization and prefetch/select-related for common reports.
- Background tasks for scheduled monitoring where required.
- Structured application logging and monitoring.
- Database backup and tested restore process.
- HTTPS and secure private-file delivery in production.
- Documented deployment, migration and rollback procedures.

## 22. QA strategy and release gates

### 22.1 Test levels

1. **Unit tests:** model validation, calculations, selectors, permissions and service rules.
2. **Integration tests:** database constraints, transaction boundaries, file storage, audit events, payment and stock workflows.
3. **View/API tests:** authentication, authorization, invalid IDs, CSRF behavior where applicable, error responses and redirects.
4. **End-to-end workflow tests:** owner setup, user assignment, purchasing/receiving, POS checkout, returns and reports.
5. **Cross-device tests:** desktop, tablet portrait/landscape, phone portrait/landscape, keyboard and barcode scanner.
6. **Concurrency tests:** duplicate checkout, stock contention, terminal lease race, transfer/receiving, invoice allocation and Z-close.
7. **Security tests:** cross-store access, forged IDs, private-file access, permission escalation, session isolation and data leakage.
8. **User acceptance tests:** real business scenarios reviewed by owner/manager/cashier/finance personas.

### 22.2 Standard regression checklist

- Existing single-store customers retain expected workflows.
- Multi-store users see only assigned stores and authorized actions.
- No-assignment users receive no implicit global access.
- POS requires a primary store and matching terminal.
- Warehouse IDs are validated against selected store.
- Transfer validates both source and destination.
- Stock ledger balances reconcile.
- Purchase receipt and returns reconcile supplier and inventory balances.
- Sale totals, discounts, tax, payment and change reconcile.
- Payment proof remains private and correctly associated.
- Return quantities cannot exceed eligible original sale quantities.
- Historical records remain unchanged after user reassignment.
- Reports and exports match their source data.
- Audit records identify actor, action, target and timestamp.
- Mobile and desktop layouts remain usable.
- Migrations are reversible where practical and safe backup/restore is available.

### 22.3 Release gates

Do not mark a module complete solely because a page renders or a targeted test passes. A release-ready workflow requires:
- Requirements and acceptance criteria reviewed.
- Code review and automated tests passed.
- Migration and MySQL/MariaDB validation passed for database-sensitive work.
- Permission and cross-store tests passed.
- User interface verified on relevant devices.
- Help/user guide updated.
- Backlog status and commit/test evidence recorded.

Do not describe the product as production-ready, BIR-approved/accredited or BIR-compliant until applicable legal validation, approvals, security controls, deployment controls, backup/restore, and complete regression evidence are established.

## 23. Project delivery plan and workstreams

The exact sequence may change when code dependencies or regulatory validation require it. Keep each delivery small enough to test.

| Workstream | Scope | Exit criteria |
|---|---|---|
| A. Product definition and public experience | Landing page, target personas, inquiry/demo/registration model, product claims | Commercial model decisions documented; public journey and claims reviewed |
| B. Identity and onboarding | Authentication, BusinessEntity, branches, warehouses, terminals, initial owner and setup progress | New business can be configured without duplicate identities or unsafe defaults |
| C. Access and security | Roles, permissions, ENH-322 assignments, primary POS store and audit | Single/multi-store authorization and server-side boundary tests pass |
| D. Catalog foundation | Units, categories, brands, products, variants, barcodes, pricing and tax flags | Product lifecycle and data quality verified |
| E. Purchasing and inventory | Suppliers, purchase orders, approvals, receiving, stock ledger, batches, adjustments, transfers, counts and expiry | Inventory and supplier balances reconcile |
| F. POS and payments | Terminal lease, cart, pricing, discounts, tax, split payments, proofs, checkout and receipt | End-to-end sale and failure/rollback scenarios pass |
| G. Returns and accountability | Returns/refunds, X/Z readings, shift/cash reconciliation | Original transaction linkage and business-day close verified |
| H. Compliance and invoicing | Registration, permits, approvals, series, official invoice issuance and electronic journal | Taxpayer-specific CPA/BIR validation and applicable acceptance evidence complete |
| I. Expenses and reporting | Expenses, dashboards, reports, exports, reconciliation | Reports reconcile and permissions are verified |
| J. Help and commercial operations | Help center, support, subscription/billing if approved, admin operations | Support and deployment responsibilities documented |
| K. Release readiness | Security, performance, backup/restore, observability, deployment, training and UAT | Release checklist signed off; known limitations disclosed |

### 23.1 Implementation governance

For every enhancement:
1. Inspect current GitHub `master` and related tests before editing.
2. Write the user story, business rules, scope and acceptance criteria.
3. Identify affected modules, models, URLs, permissions, services and reports.
4. Record dependencies and data migration/rollback concerns.
5. Implement the smallest coherent change.
6. Add success, failure, permission, cross-store, concurrency and regression tests as applicable.
7. Run Django checks, migration checks, targeted tests and full suite for high-risk/shared changes.
8. Review GitHub Actions results.
9. Provide the user a clear pull/test/UI verification signal.
10. Update documentation and backlog with evidence; do not claim user acceptance before the user verifies it.

### 23.2 Documentation set

- `README.md`: project overview, setup and links.
- `ENHANCEMENT_BACKLOG.md`: work items, priority, status and evidence.
- `docs/PROJECT_ARCHITECTURE_AND_DEVELOPMENT_ROADMAP.md`: architecture, invariants, risks and delivery sequence.
- `docs/END_TO_END_PRODUCT_JOURNEY_AND_USER_STORIES.md`: product-wide user journey and requirements (this document).
- `docs/POS_WORKSPACE_AND_USER_GUIDE.md`: cashier workflow and POS QA.
- `docs/ENH-283_INVOICE_NUMBERING_AND_SERIES_DESIGN.md`: invoice numbering and series design.
- `docs/BIR_POS_INVOICING_COMPLIANCE_ASSESSMENT.md`: preliminary compliance assessment, not certification.
- `docs/POS_CARD_TERMINAL_ECR_INTEGRATION.md`: planned physical card-terminal integration.
- Module-specific guides and runbooks should be added when a workflow is sufficiently stable to document for operators.

## 24. Open decisions register

These are deliberate decision points; do not silently invent answers.

| ID | Decision | Why it matters | Required owner / evidence |
|---|---|---|---|
| D-01 | Hosted SaaS, customer-managed installation, or both as supported commercial offerings | Changes tenant provisioning, operations, support, billing and deployment | Product owner/business decision |
| D-02 | Public self-service signup versus inquiry/assisted onboarding | Changes landing CTA, verification, account provisioning and tenant ownership | Product owner/business decision |
| D-03 | Subscription plans, pricing, trial and billing | Must not publish invented prices or entitlements | Product owner/business decision |
| D-04 | BusinessEntity ownership and tenant isolation model | Foundational for multi-customer hosting | Architecture/security review |
| D-05 | Store Owner / Super Administrator cross-store policy | Controls global data visibility and support operations | Security/product approval |
| D-06 | Approval matrix and spending limits | Affects purchase orders, expenses, adjustments and returns | Business owner requirements |
| D-07 | Cashier shifts and Z-reading scope (terminal, store or sales operation) | Determines closing and reconciliation model | Accounting/operations + regulatory review |
| D-08 | Official invoice document types, authorization scope and e-invoicing applicability | Legal/tax dependent | Philippine CPA/tax specialist and BIR |
| D-09 | Payment gateway and physical terminal providers | Affects checkout, reconciliation and commercial integrations | Provider documentation and merchant agreement |
| D-10 | Receipt printer deployment model (browser print, local agent, direct ESC/POS) | Affects device support and hosted deployment | Hardware/operations decision |
| D-11 | Customer data retention, deletion and loyalty consent | Privacy obligations | Privacy professional / business owner |
| D-12 | Data migration/import from existing POS or spreadsheets | Onboarding scope and data quality | Product owner/customer discovery |

## 25. Traceability to existing modules and backlog

The existing application map includes: Dashboard, Accounts, Stores, Audit Logs, Catalog, Inventory, Suppliers, Customers, Purchasing, Sales/POS, Promotions, Expenses and Reports. The user journey above organizes them by the order a business encounters them; it does not imply every feature is complete.

Important existing workstreams to preserve:
- ENH-281 to ENH-298: Philippine tax/invoicing, receipt, X/Z readings and cashier accountability.
- ENH-299 to ENH-304: future customer portal and loyalty.
- ENH-305 to ENH-313: terminal gate, POS workspace, mobile, barcode and payment-proof UX.
- ENH-314: architecture roadmap.
- ENH-315: taxpayer/branch regulatory approval and invoice-series configuration.
- ENH-316 to ENH-317: receipt policy and total quantity.
- ENH-318: in-app Help & FAQ.
- ENH-319: planned physical card-terminal/ECR integration.
- ENH-320: registration evidence.
- ENH-321: permits and licenses.
- ENH-322: explicit user store access and multi-store operations.
- ENH-323: this end-to-end product journey and user-story blueprint.
- ENH-324: planned Delivery & Dispatch Management for internal transfers and external customer deliveries.

Treat the backlog and source code as the status authorities. This guide is the target journey and acceptance reference; update it as requirements are approved and implementations are verified.

## 26. Journey R — Delivery and dispatch management (ENH-324)

**Status:** Approved product direction; planned capability, not currently claimed as implemented.

### 16.1 Purpose and delivery types

Provide one delivery-and-dispatch capability for coordinating the physical movement of goods while keeping inventory and sales as the authoritative transaction records.

- **Internal delivery:** Move goods between stores/branches or warehouses. This is an operational execution layer over Inventory Transfers, not a second stock-transfer ledger.
- **External delivery:** Deliver goods to a customer or business address. This is an operational execution layer linked to the originating Sales Order or Sale, not a second sale or stock deduction.
- Support company drivers/vehicles and authorized third-party drivers, couriers or transport providers.

### 16.2 Internal delivery workflow

1. Create or select an authorized stock transfer with source and destination.
2. Approve the transfer where the configured approval policy requires it.
3. Pick, pack and verify quantities at the source.
4. Create/associate a delivery dispatch record and assign a driver, vehicle and schedule.
5. Record actual dispatch; the transfer's stock-in-transit treatment remains controlled by the inventory-transfer workflow.
6. Record arrival and destination receiving inspection.
7. Reconcile dispatched, received, damaged, missing and rejected quantities.
8. Complete the delivery and transfer only after the required receiving confirmation and inventory posting rules are satisfied.

### 16.3 External delivery workflow

1. Create/select the originating sales order or sale and confirm delivery eligibility.
2. Capture the delivery address, recipient/contact details and delivery instructions.
3. Schedule the delivery and assign a driver/vehicle or external carrier.
4. Pick, pack and verify order lines.
5. Dispatch and record the actual departure time.
6. Track progress and record arrival/attempt outcomes.
7. Capture recipient identity/confirmation and proof of delivery where appropriate.
8. Reconcile delivered, partial, refused, damaged or returned quantities, delivery fees and any authorized collection/payment.
9. Close the delivery without duplicating the originating sale, payment or inventory movement.

### 16.4 Delivery record and resources

A delivery record should include:
- Unique delivery reference, type, status, priority and originating transfer/order/sale.
- Origin store/warehouse and destination store/warehouse or customer delivery address.
- Scheduled dispatch, actual dispatch, estimated arrival, actual arrival, completion and return-to-origin timestamps as applicable.
- Driver assignment, driver contact and employment/provider relationship; collect license details only where operationally necessary and protect them as personal information.
- Vehicle assignment, plate/registration reference, type, capacity and ownership/provider classification.
- Delivery line items with ordered/requested, prepared, dispatched, received/delivered, damaged, missing, refused and returned quantities as applicable.
- Recipient/receiver name, confirmation, signature or photo evidence where appropriate, notes and exception reason.
- Delivery costs such as fuel, tolls, parking, courier fees and other approved expenses, linked to the appropriate expense/reconciliation workflow.

Driver and vehicle master records should be reusable and maintain active/inactive status. Support third-party delivery providers without requiring every courier to become an internal employee account.

### 16.5 Statuses and timestamps

Use controlled, auditable state transitions rather than free-form status editing. The normal path may include Planned, Preparing, Ready for Dispatch, Dispatched/In Transit, Arrived, and Completed. Exception outcomes include Partially Delivered, Delivery Failed, Cancelled and Returned to Origin. Not every delivery type must use every state.

Record event timestamps server-side when the corresponding action is accepted, together with the acting user and event. Keep scheduled and estimated times distinct from actual event times. Correcting an event must preserve the original value and record the correction reason and actor.

### 16.6 Core business and inventory rules

1. A delivery may contain multiple product lines and partial quantities.
2. Internal delivery must reference a transfer and must not deduct stock a second time. Inventory in transit and destination receipt remain governed by the transfer ledger.
3. External delivery must reference the appropriate sales order/sale and must not create a duplicate sale, payment or stock deduction.
4. Dispatch, receiving, completion, cancellation and return actions require the appropriate module permission and store access.
5. Internal transfers require authorization for both source and destination stores/warehouses; validate both ends server-side.
6. A warehouse must belong to the selected authorized store. Never trust a hidden dropdown or client-supplied ID.
7. Prevent conflicting driver/vehicle assignments where scheduling policy requires exclusive availability; account for delivery duration, return/turnaround and reassignment.
8. A delivery cannot be marked fully completed while unresolved quantity discrepancies or required confirmations remain.
9. Failed, partial, refused and returned deliveries require a reason and explicit inventory/payment/expense resolution. Do not silently restore stock or refund a customer.
10. Preserve the complete delivery and source-transaction history. Status updates and reassignment must not rewrite the original sale or transfer.
11. Audit creation, approval, assignment/reassignment, dispatch, arrival, receiving, completion, cancellation, exception resolution and proof changes.
12. Enforce access to customer addresses, driver personal data and proof-of-delivery files using least privilege and private storage.

### 16.7 Reports and acceptance criteria

Provide operational views/reports for pending dispatches, deliveries in transit, delayed/overdue deliveries, completed/partial/failed deliveries, driver and vehicle utilization, delivery duration, delivery cost and exception rates. Filters must respect store access and delivery type.

Acceptance requires tests for:
- Internal delivery linked to a transfer with no duplicate stock movement.
- External delivery linked to an order/sale with no duplicate sale/payment/stock deduction.
- Partial, damaged, missing, refused, failed, cancelled and returned outcomes.
- Unauthorized source/destination store or warehouse IDs.
- Driver/vehicle schedule conflicts and reassignment.
- Correct server-side timestamps, actor audit and correction history.
- Private proof-of-delivery access and upload validation.
- Delivery expenses and reconciliation.
- Desktop/mobile usability and end-to-end regression of transfers, receiving, sales, returns and reports.

### 16.8 Delivery phases

1. **Foundation:** Delivery records, internal/external types, reusable driver/vehicle records, assignment, scheduling and dispatch timestamps.
2. **Completion:** Receiving, proof of delivery, partial/failure/return handling and quantity reconciliation.
3. **Financial and reporting:** Delivery expenses, fees, reconciliation and operational reports.
4. **Advanced logistics:** Multi-stop route planning, customer notifications and optional live GPS tracking, only after provider, privacy, connectivity and cost requirements are validated.

Live GPS tracking, route optimization and courier integrations are not prerequisites for the first release.


## 27. Journey S — Online storefront, customer-selected branch and omnichannel order fulfillment (ENH-325)

**Status:** Approved product direction; planned capability, not currently claimed as implemented.

### 27.1 Customer storefront and identity

Provide each retailer/business with a customer-facing online storefront connected to the same authoritative catalog, pricing rules, customer records and inventory services used by its physical operations.

- Customers may register and sign in, maintain contact details and multiple delivery addresses, and view their orders.
- Support guest checkout as an option where the retailer enables it; do not force account creation for every purchase. Offer account creation after checkout without duplicating the order.
- Customer accounts are a separate identity domain from employee/staff accounts. An online customer must not gain POS, administration or internal operational access.
- Show only products published for online sale, with channel-specific price/availability policy where configured. Do not expose cost, internal stock locations, supplier data or operational notes.
- The storefront may be separately branded per retailer. A shared multi-retailer marketplace is a later, separate product decision.

### 27.2 Customer-selected store/branch

The customer should choose the store/branch that will process and fulfill the order, similar to branch selection in food-ordering applications.

1. Ask for a delivery address or allow the customer to enter a city/area/postal code; request browser location only with clear consent.
2. Find branches that are active, accept online orders, serve the entered address and can support the selected fulfillment method.
3. Show eligible branches with useful information such as branch name, address/area, distance where location is available, pickup/delivery eligibility, estimated preparation range and service availability.
4. Recommend the nearest eligible branch as a convenience, but let the customer select another eligible branch. Do not assume the nearest branch is always the best choice.
5. The selected branch becomes the order's fulfillment store and is retained as a snapshot on the order. Reconfirm the branch if the customer changes delivery address or fulfillment method.
6. The cart is branch-specific. If the customer changes branch, revalidate every cart line, price, promotion, availability and delivery eligibility; clearly explain items that are unavailable or changed before allowing checkout.

The customer selects a **store/branch**, not an internal warehouse. A branch may have multiple warehouses, stockrooms or locations. The system and authorized branch staff determine the warehouse/location from which each item is picked.

### 27.3 Branch-level availability and default selling-warehouse rule

The online storefront must not treat all stock physically owned by a branch as immediately sellable. The first release follows the same operational distinction as the branch POS:

- Each branch has one designated default warehouse/location (Warehouse.is_default=True), which is the POS operating location. For a branch that accepts online orders, this default location is also the initial online selling/fulfillment stock source. It should represent the storefront/sales-floor location (for example, Storefront or Floor), not a distant bulk-storage warehouse.
- Display online availability using eligible stock in that selected branch's default warehouse only. Do not aggregate stock from secondary Backroom, stockroom or Warehouse locations into the online quantity.
- Stock in a secondary warehouse remains branch-owned inventory, but is not available for online sale until staff perform an authorized inventory transfer/replenishment into the default selling warehouse. For example, if Storefront has 5 units and Warehouse1 has 50, the online customer sees availability based on the 5 Storefront units, not 55. After 20 units are transferred into Storefront, the online available quantity can increase accordingly.
- This rule also gives staff a practical picking boundary: online orders are prepared from the location intended to serve the physical store. A distant storage warehouse does not silently become a fulfillment source just because it contains stock.
- Treat is_default as a store-scoped operational default, not a global default. Preserve the existing meaning that POS uses the store's default warehouse. Do not let a customer select a warehouse or see internal warehouse names, bin locations or sensitive stock figures.
- If a branch has no valid default selling location, or its default location is inactive/not eligible for selling, do not publish online availability for that branch until an authorized administrator resolves the setup. Do not silently fall back to another warehouse.
- Calculate available-to-promise from the default location's eligible on-hand stock, subtracting active reservations and committed quantities and excluding damaged, quarantined, expired or otherwise ineligible stock. Apply safety stock and online channel rules.
- Revalidate availability when the cart is refreshed and again inside the checkout transaction. Atomically reserve stock from the default location or fail clearly; never trust quantities previously displayed in the browser.
- Record the exact branch, default warehouse/location, product/variant, batch/lot where applicable, quantity and reservation status for every allocation. Apply the relevant inventory rotation rules (such as FEFO for expiry-tracked stock).
- Replenishment from secondary warehouses must use the existing controlled Inventory Transfer workflow, with source/destination validation, audit trail and stock ledger entries. Do not create a second replenishment ledger in ecommerce.
- Prevent concurrent checkouts from reserving the same units. Expired/abandoned reservations must be released through a controlled, audited process.
- A later phase may introduce explicitly configured additional online-picking locations or multiple fulfillment zones, but do not infer sellability from warehouse existence or stock balance. Any such expansion must be a deliberate branch-level policy with clear picking rules and tests.

### 27.4 Cart, checkout and order creation

1. Customer browses/searches the online catalog for the selected branch.
2. Customer adds products/variants and quantities to a branch-specific cart.
3. The system calculates authoritative prices, taxes, eligible promotions, delivery/pickup charges and totals server-side.
4. Customer chooses delivery or store pickup, confirms address/contact details and provides delivery instructions where relevant.
5. Customer chooses a payment method enabled by the retailer and available for that branch/order.
6. Before confirmation, show the selected branch, items, quantities, price/tax/discount breakdown, fulfillment method, delivery fee and expected preparation/delivery information.
7. On confirmation, create an online sales order with a unique reference, selected fulfillment branch, customer/guest snapshot, address snapshot, order lines, price/tax snapshots, payment intent/status and reservation records.
8. If stock cannot be reserved or a price/eligibility rule changed, do not silently accept the stale cart. Explain the issue and require customer confirmation of the revised order.
9. An order is not automatically a completed sale. Keep order, sale, payment, stock reservation/movement and delivery as distinct linked records with explicit posting events and idempotent transitions.

### 27.5 Preparation, readiness and delivery timing

Use a two-part time promise rather than promising an exact delivery time immediately at checkout:

- **Preparation estimate:** The selected branch's expected time to accept, pick, pack and mark the order ready. This may be based initially on a configurable branch preparation range and later on product mix, workload, operating hours and historical performance.
- **Delivery estimate/window:** Calculated from the time the order is expected to be ready, courier/driver availability, pickup time, travel estimate, service area and delivery-provider quote/commitment.

Recommended first-release customer options:
- **Deliver as soon as ready (ASAP):** Default option. Show an estimated preparation range and a delivery ETA/range that is clearly provisional until dispatch is confirmed.
- **Schedule delivery:** Optional selection of a supported future delivery window. Only offer slots that the branch and delivery method can actually serve; reserve or capacity-control the slot according to the agreed policy.
- **Store pickup:** Show an estimated ready time and notify the customer when the order is ready for collection.

Operational timing rules:
1. Order placement is not the same as preparation start, ready time, courier booking, dispatch or delivery completion. Record these as separate events.
2. The branch accepts/rejects or automatically accepts only under a deliberate retailer policy. Staff then pick and pack the order and record substitutions/shortages only with customer approval.
3. For ASAP third-party delivery, normally request the courier quote early enough to calculate a useful estimate, but create/confirm the actual courier booking close to readiness or when packing is nearly complete. This reduces driver waiting, cancellation and inaccurate pickup timing. Provider capabilities and fees may require a different booking window.
4. For scheduled delivery, reserve a delivery capacity window and coordinate preparation so the order is ready before the planned pickup. Do not dispatch early without customer agreement.
5. Once ready, confirm/refresh courier availability and ETA, book/assign the driver, then record actual dispatch and send the customer the confirmed tracking/ETA details.
6. If preparation is delayed, a courier is unavailable, a provider quote changes or the customer address is outside service, notify the customer and offer an explicit revised ETA, alternative slot, pickup or cancellation/refund according to policy.
7. Store operating hours, cut-off times, holidays, delivery zones, maximum order size, product handling requirements and capacity limits must be considered before promising a slot.
8. Distinguish estimated times from confirmed appointments and actual event timestamps. Never present a provisional estimate as a guaranteed delivery time.

### 27.6 Payments and order status

Support only the methods enabled by the retailer and merchant/provider account, potentially including COD, GCash, Maya, bank transfer, card/hosted checkout and payment at pickup.

- Manual bank-transfer proof may reuse the existing private payment-proof pattern, with separate verification and reconciliation.
- Online payment status must be confirmed through trusted server-to-server provider notifications/API verification, not merely a browser redirect or customer screenshot. Apply signature verification, idempotency, retry/reconciliation and duplicate-event handling.
- COD remains outstanding until collected and reconciled under the retailer's cash-accountability process.
- Keep payment attempts, authorizations, captures, refunds and proof verification separate from the order lifecycle.
- Customer-visible order statuses should be understandable and mapped from controlled internal transitions, for example: Awaiting Confirmation, Confirmed, Preparing, Ready, Out for Delivery, Ready for Pickup, Completed, Cancelled or Refund in Progress. Payment status should be shown separately where useful.

### 27.7 Fulfillment and delivery integration

- First release: one selected fulfillment branch per order. That branch owns order acceptance, picking, packing, stock allocation and handoff.
- Support delivery by the retailer's own driver, third-party delivery provider, or customer pickup.
- Keep an internal delivery record as the system of record for dispatch, provider reference, driver, status, ETA, proof of delivery and exceptions. Integrate with ENH-324 rather than creating a parallel delivery ledger.
- Use provider adapters so quote, booking, cancellation, tracking, webhook and proof-of-delivery behavior can vary by provider without coupling order logic to one courier.
- Provider integrations are subject to commercial onboarding, API availability, service coverage, merchant eligibility and testing. Keep manual dispatch fallback where practical.
- Later phases may consider order routing to another branch, split fulfillment, inter-branch transfer, substitutions and marketplace channels. These must not be silently introduced into the first release.

### 27.8 Security, privacy and failure handling

1. Validate branch, warehouse, product, price, promotion, address/service-area and fulfillment eligibility on the server for every order action.
2. A customer may see only their own orders, addresses, payment details and permitted delivery tracking. Guest order access must use a secure, expiring verification mechanism rather than a guessable order number.
3. Never expose staff accounts, private warehouse data, internal notes, driver personal information or private proof files to customers.
4. Protect customer data with consent, purpose limitation, retention controls and access logging appropriate to applicable Philippine privacy requirements.
5. Use transactional order creation and stock reservation; use idempotency for checkout, payment callbacks and courier webhooks.
6. Define cancellation cutoffs and explicit outcomes for pre-acceptance, preparing, ready, dispatched and failed-delivery states. Do not automatically release stock, refund payment or restock returned goods without checking the actual fulfillment/payment state.
7. Handle partial fulfillment, damaged/missing items, failed delivery, customer refusal, unavailable courier, address correction and return-to-origin with explicit approval and audit history.

### 27.9 Acceptance criteria and phased delivery

Minimum acceptance tests:
- Customer sees only branches eligible for the address, operating hours and selected fulfillment method.
- Customer can choose a different eligible branch from the nearest recommendation.
- Branch availability aggregates only eligible inventory from that branch's warehouses.
- Reservations, safety stock and ineligible/expired/damaged stock are excluded from customer availability.
- Customer never receives internal warehouse/bin details.
- Branch switching revalidates cart lines, price, promotions, stock and delivery fee.
- Concurrent checkouts cannot oversell; stale stock fails gracefully.
- Stock allocation records identify the actual warehouse/location and batch where applicable.
- Order creation does not prematurely post a completed sale or duplicate payment/stock/delivery records.
- ASAP, scheduled delivery and pickup estimates/slots respect branch and provider capacity.
- Courier booking, dispatch, ETA changes, failure and cancellation are auditable and customer-visible where appropriate.
- Customer/guest access cannot reveal another customer's order or private data.
- Payment webhooks and courier callbacks are authenticated and idempotent.
- Existing POS, inventory, transfers, returns, customer and reporting workflows remain correct.

Suggested phases:
1. Customer storefront identity, catalog publication, branch discovery/selection and branch-aware availability.
2. Cart, checkout, online Sales Order and Order Management, transactional reservations and staff acceptance/picking/packing.
3. COD/manual bank transfer and hosted payment integrations with reconciliation.
4. ASAP/scheduled delivery, pickup, ENH-324 integration, provider adapters and customer notifications/tracking.
5. Advanced multi-branch routing/split fulfillment, marketplaces and cross-channel analytics after operational evidence supports them.


### 27.10 Online Order Management team and staff work queue

All customer orders in the initial release are submitted through the online storefront. Phone ordering is out of scope for the initial release. Staff do not need to create a separate order through a second channel merely to process an online order; they work from the shared Order Management queue.

Provide a branch-aware **Online Order Management** work queue for authorized staff. Introduce an **Online Order Staff / Online Order Processor** permission profile (implemented through the existing role and permission system, not a separate authentication system). A manager may also be granted these permissions. The role is responsible for monitoring new orders, validating order details, confirming availability/pricing, communicating with customers, coordinating picking/packing, and handing ready orders to delivery or pickup operations.

The queue should support:
- New / awaiting review orders, separated by fulfillment branch and regular versus bulk order type.
- Assignment to an authorized processor, owner/manager visibility, age/SLA indicators and priority flags.
- Order detail with customer contact/address, selected branch, line items, requested quantities/units, price/tax/discount snapshots, payment state, fulfillment method and customer instructions.
- Availability and pricing recheck, accept/reject with a reason, request customer clarification, issue/revise a quotation where applicable, and record customer acceptance.
- Pick-list/packing workflow, actual picked quantities, shortages, damaged items and customer-approved substitutions.
- Ready-for-dispatch / ready-for-pickup handoff, delivery coordination through ENH-324, customer notifications and exception handling.
- Complete status history and audit trail recording actor, timestamp, changes and customer communications.

Keep permissions granular. Order staff may process only orders for branches they are explicitly authorized to access; they must not gain inventory adjustment, payment verification, refund approval or other module permissions automatically. Server-side branch/warehouse checks apply to every action. Store/customer-facing order status is distinct from internal staff workflow status.

### 27.11 Regular and bulk-order customer journeys

**Regular online order**
1. Customer chooses an eligible branch and delivery or pickup.
2. Customer browses the published catalog, adds products to the cart and checks out.
3. The system revalidates price, promotions, branch eligibility and default-selling-location availability, then applies the configured reservation policy.
4. The order enters the branch's Online Order Management queue. The processor reviews and accepts it (or the retailer may later enable controlled auto-acceptance).
5. Branch staff pick and pack the order, record any approved changes, and mark it ready.
6. Delivery is booked/assigned close to readiness for ASAP orders, or the reserved delivery window is followed. Pickup customers are notified when ready.
7. Customer receives status updates through completion or a controlled exception/cancellation path.

**Bulk order**
Provide a dedicated **Bulk Order** page in the same online customer portal; do not create a separate ordering platform. It should support:
- Search/add multiple products and enter quantities efficiently.
- Display supported units of measure and pack/case/box conversion rules. Do not let customers enter ambiguous case quantities without a defined product-unit conversion.
- Optional spreadsheet/CSV upload using a published template, with row-level validation and a review screen before submission.
- Reorder from prior orders and save a reusable shopping list in a later phase.
- Show indicative availability and applicable customer pricing, clearly marked as subject to confirmation for large quantities.
- Submit a bulk order for staff review, with requested delivery/pickup method, address and preferred timing.

Bulk-order handling:
1. Submission creates an **Awaiting Review / Quotation** order request. Submission alone does not guarantee stock, lock inventory indefinitely, or constitute a completed sale.
2. An Online Order Processor reviews requested quantities, unit conversions, customer eligibility/pricing, branch selling-location availability, preparation capacity and delivery constraints.
3. If items, quantities, price, fees or timing need changes, staff issue a revised quotation/order proposal with a clear expiry and reason. The customer must accept material changes before the order proceeds.
4. Once the customer accepts and the branch confirms the order, revalidate and atomically reserve eligible stock from the designated default selling location. If stock is no longer available, offer a revised quantity, later fulfillment date or cancellation; never silently substitute.
5. Confirm the preparation estimate and delivery/pickup plan. Bulk orders may need a longer preparation lead time; an initial planning assumption is **1–2 business days**, configurable by branch/order workload and shown only when staff/capacity can support it. It is not a universal guarantee.
6. Staff pick, pack and reconcile actual quantities. Any shortage, damage or substitution requires explicit customer approval and a recorded order revision.
7. Notify the customer when preparation is complete and the delivery/pickup arrangement is confirmed. For delivery, arrange the courier/driver close to readiness unless a scheduled slot requires earlier capacity reservation.
8. Convert/post the sale and settle payment at the explicitly defined business event; maintain separate order, reservation, sale, payment and delivery records.

### 27.12 Notifications, service levels and operational safeguards

- Notify the customer when the order is submitted, accepted/quoted, awaiting customer approval, preparation starts where useful, ready, dispatched, delayed, available for pickup, completed, rejected or cancelled.
- Notifications must not expose sensitive customer or payment data; provide a secure portal link for detailed order information.
- Track time in each queue state and flag orders approaching or exceeding configured review/preparation targets. These are operational targets, not guaranteed delivery promises.
- Configure regular and bulk-order preparation ranges separately by branch, business hours and workload. Bulk preparation may take longer than regular orders.
- Do not start a courier's paid waiting period before the order is reasonably ready. Refresh provider quote/availability and communicate material ETA or fee changes before confirming where provider terms allow.
- Define capacity limits, order cut-off times, branch holidays, maximum quantities, heavy/bulky-item handling and delivery-zone constraints.
- A failed notification must not change order/payment/reservation state; retry delivery and retain an auditable notification outcome.
- Do not auto-cancel, refund, release reservations or restock goods solely because a notification or courier callback failed. Use explicit state-aware recovery.

### 27.13 Additional acceptance criteria

- Regular and bulk online orders enter the same branch-scoped Order Management system and appear in the correct staff queue.
- Phone orders are not required for the initial release; any later staff-assisted order entry is a separately approved channel.
- Online Order Staff can process orders only for explicitly assigned/authorized branches.
- Staff actions, quotation revisions, customer approvals, stock rechecks, reservation, picking, packing and handoff are audited.
- Bulk upload rejects invalid products, unknown SKUs, invalid units, negative/zero quantities and malformed rows with row-level feedback; valid rows are not silently altered.
- A bulk order awaiting review does not promise or indefinitely reserve stock. Acceptance rechecks stock and uses a concurrency-safe reservation.
- Bulk order lead times are estimates governed by branch capacity and customer confirmation, not hard-coded guarantees.
- Staff cannot silently change quantities, prices, substitutions, branch or delivery fees after customer approval.
- Existing customer portal, inventory, POS, payments, delivery and reporting permissions remain separate and correctly enforced.
