# SaaS Platform Architecture, Process Flows & UI/UX Wireframes

> Status: Target architecture and design specification — planned, not implemented.
> Prepared: 16 December 2026.
> Scope: Multi-tenant retail SaaS platform, tenant administration, subscriptions, domains, customization, core retail operations, online ordering and future user documentation.

This document translates the agreed product direction into a shared architectural and UX reference. It is intended to guide implementation in small, testable increments. Diagrams and wireframes are conceptual; they do not assert that the screens, services or integrations already exist.

## 1. Product vision and design principles

Build one maintainable retail-management platform that can serve many independent businesses. Each subscribing Business Entity receives its own isolated business workspace, configuration, users, branches, inventory, sales, customers and reports.

Guiding principles:

1. **One shared core, isolated tenants.** Share application code and common services; never share tenant business data or authorization boundaries.
2. **Business owner is tenant administrator.** A Store Owner administers every branch belonging to their own Business Entity, but cannot access another tenant.
3. **Platform administrator is not a tenant owner.** Super Administrators operate the SaaS platform and have controlled platform-wide support capabilities.
4. **One source of truth per business process.** POS, online regular orders and bulk orders use shared catalog, inventory, order, payment, sales and delivery services.
5. **Configuration before code forks.** Branding, supported UI preferences, feature entitlements and approved extensions should meet common needs without creating a customer-specific application fork.
6. **Secure by default.** Enforce tenant scope and permissions on the server for every read and write; UI hiding is not authorization.
7. **Incremental delivery.** Document the target, implement only when dependencies and acceptance tests are ready, and label planned versus implemented functionality honestly.
8. **Recoverable commercial lifecycle.** Subscription expiry must not immediately delete business data; use a defined grace, suspension, recovery, retention and export policy.

## 2. Actors and responsibility boundaries

| Actor | Responsibility | Boundary |
|---|---|---|
| Platform Super Administrator | Tenant onboarding support, plans, subscription operations, domain administration, platform health and controlled support | Platform-wide actions are audited; access to tenant business data is not casual or unrestricted |
| Store Owner | Administers their Business Entity, branches, employees, settings, subscription and permitted customizations | Own Business Entity only |
| Store Manager | Runs assigned branch operations and supervises staff | Explicitly assigned branches |
| Cashier | POS checkout, receipts and permitted cashier operations | Assigned branch and own operational permissions |
| Inventory / Purchasing / Finance Staff | Performs role-specific operational tasks | Assigned branches and least privilege |
| Online Order Staff | Reviews, quotes, confirms, picks/packs and coordinates online regular/bulk orders | Assigned branches; no automatic refund, stock adjustment or payment-verification authority |
| Online Customer | Browses, places and tracks their own orders | Customer portal; no employee/admin access |
| Support / Implementation Staff | Helps configure a tenant under an approved support process | Time-bound, reason-coded, auditable access where permitted |

Customer identities and employee identities are separate account domains. A customer account must never become an employee account merely because the email address matches.

## 3. Logical architecture

### 3.1 Platform context

```mermaid
flowchart TB
    SaaS[Retail SaaS Platform]
    PA[Platform Administration]
    TEN[Tenant / Business Workspace]
    SUB[Subscription & Entitlements]
    DOM[Domain & Tenant Routing]
    CORE[Shared Retail Application]
    PA --> TEN
    PA --> SUB
    PA --> DOM
    TEN --> CORE
    SUB --> TEN
    DOM --> TEN
    CORE --> OPS[POS, Catalog, Inventory, Purchasing, Sales, Reports]
    CORE --> OM[Order Management]
    OM --> WEB[Online Storefront]
    OM --> BULK[Bulk Order Portal]
    OM --> DEL[Delivery / Dispatch]
```

### 3.2 Layered application view

```mermaid
flowchart TB
    subgraph Entry["Experience and entry points"]
      ADMIN[Platform Admin Portal]
      OWNER[Business Admin Workspace]
      STAFF[Branch Staff Workspace]
      POS[POS Workspace]
      ONLINE[Customer Storefront]
    end
    subgraph App["Django application and domain services"]
      ROUTE[Tenant and domain resolver]
      AUTH[Authentication, roles and permissions]
      TENANT[Tenant context and scope enforcement]
      ENT[Subscription entitlement checks]
      CONFIG[Tenant settings, branding and UI preferences]
      DOMAINS[Domain services]
      subgraph Domains["Business domains"]
        CAT[Catalog and pricing]
        INV[Inventory and reservations]
        PUR[Purchasing and receiving]
        ORD[Central Order Management]
        SALE[Sales, payments and returns]
        SHIP[Delivery and dispatch]
        REP[Reports and audit]
      end
      EXT[Approved integration and extension adapters]
    end
    subgraph Infra["Infrastructure"]
      DB[(Relational database)]
      FILES[(Private file storage)]
      JOBS[Background jobs and scheduler]
      OBS[Logs, metrics, alerts and backups]
      PAY[External payment providers]
      COURIER[Courier / delivery providers]
      MAIL[Email / SMS providers]
    end
    ADMIN --> ROUTE
    OWNER --> ROUTE
    STAFF --> ROUTE
    POS --> ROUTE
    ONLINE --> ROUTE
    ROUTE --> AUTH --> TENANT
    TENANT --> ENT
    TENANT --> CONFIG
    TENANT --> DOMAINS
    DOMAINS --> CAT
    DOMAINS --> INV
    DOMAINS --> PUR
    DOMAINS --> ORD
    DOMAINS --> SALE
    DOMAINS --> SHIP
    DOMAINS --> REP
    DOMAINS --> EXT
    CAT --> DB
    INV --> DB
    PUR --> DB
    ORD --> DB
    SALE --> DB
    SHIP --> DB
    REP --> DB
    DOMAINS --> FILES
    DOMAINS --> JOBS
    DOMAINS --> OBS
    EXT --> PAY
    EXT --> COURIER
    EXT --> MAIL
```

The diagram is a logical target, not a mandate to create one Django app per box. Reuse existing apps and services where they already own the business rule. Avoid duplicate ledgers or competing sources of truth.

### 3.3 Tenant and operational hierarchy

```mermaid
flowchart TB
    PLATFORM[Platform]
    PLATFORM --> TENANT[BusinessEntity / Tenant]
    TENANT --> OWNER[Store Owner and tenant settings]
    TENANT --> SUB[Subscription and plan entitlements]
    TENANT --> STORES[Stores / Branches]
    STORES --> TERM[POS Terminals]
    STORES --> WH[Warehouses / Stock locations]
    STORES --> USERS[Assigned employees]
    STORES --> DATA[Branch operations and transactions]
    WH --> STOCK[Stock ledger, batches and reservations]
```

**Tenant boundary:** BusinessEntity is the tenant boundary for the initial SaaS model. A subscriber has one BusinessEntity and may operate multiple Stores/Branches within it. This mapping must be confirmed against legal entity and customer contracting requirements before production onboarding. If a customer has multiple legally distinct entities, do not silently combine them into one tenant; define a supported multi-entity account relationship separately.

## 4. Tenant isolation and authorization model

### 4.1 Access policy

| Role | Tenant access | Branch access |
|---|---|---|
| Super Administrator | Platform-wide administrative scope | All tenants/branches only through authorized platform functions |
| Store Owner | Own BusinessEntity | All branches under that BusinessEntity |
| Store Manager | Own BusinessEntity | Explicitly assigned branches |
| Cashier and operational staff | Own BusinessEntity | Explicitly assigned branches |
| Online Order Staff | Own BusinessEntity | Explicitly assigned branches |
| Online Customer | Customer-facing storefront | Own customer profile and own orders only |

A role grants capabilities; it does not independently grant access to every tenant or branch. Tenant scope and branch assignment must be checked separately from module permissions.

### 4.2 Mandatory enforcement points

- Resolve the tenant from a verified domain, authenticated tenant membership or explicit server-side selection. Never trust a tenant ID supplied by a browser without membership validation.
- Apply tenant scope to every queryset, object lookup, create/update/delete service and background job.
- Validate parent-child ownership on submitted IDs (for example, a warehouse must belong to the selected branch and tenant).
- Enforce branch assignments for employees, including direct URL access, AJAX endpoints, exports, file downloads and bulk actions.
- Keep private uploads private; authorize access through tenant- and permission-scoped views.
- Include tenant context in audit events, jobs, cache keys, object-storage paths and integration credentials.
- Use database constraints and transactional service checks where practical; application filtering alone is not enough for critical invariants.
- Never let a feature flag or hidden UI control replace backend permission checks.
- Platform support access must be explicit, limited, reason-coded and audited.

### 4.3 Tenant isolation test matrix

At minimum, tests must prove:
- Tenant A cannot list, retrieve, edit, delete or export Tenant B records.
- Cross-tenant foreign-key IDs are rejected on create and update.
- A Store Owner sees every branch in their own BusinessEntity and none from another.
- A Manager or staff member cannot access an unassigned branch.
- A customer cannot access another customer's orders or employee screens.
- Private attachments, reports, API endpoints, background jobs and cached responses remain tenant-scoped.
- Subscription suspension blocks the defined restricted operations without destroying records.
- Platform support actions are auditable and do not accidentally broaden ordinary tenant permissions.

## 5. Subscription and onboarding process

### 5.1 Subscriber lifecycle

```mermaid
flowchart TD
    A[Visitor views plans] --> B[Creates subscriber account]
    B --> C[Verifies email and accepts terms]
    C --> D[Creates BusinessEntity]
    D --> E[Selects plan and billing cycle]
    E --> F{Payment / trial accepted?}
    F -- No --> G[Pending payment or retry]
    G --> E
    F -- Yes --> H[Activate subscription and entitlements]
    H --> I[Provision tenant workspace and platform subdomain]
    I --> J[Owner completes business setup]
    J --> K[Adds branches, warehouses, terminals and employees]
    K --> L[Operational readiness checks]
    L --> M[Business starts using the system]
```

Provisioning should be idempotent: retries must not create duplicate tenant records, domains or subscriptions.

### 5.2 Subscription states

Target states: Trial, Pending Payment, Active, Past Due, Grace Period, Suspended, Cancelled, Expired. Define allowed transitions and the effective date for each. Keep billing events and payment-provider callbacks idempotent and auditable.

### 5.3 Expiry and suspension policy

- Notify owners before renewal and when payment fails.
- Use a configurable grace period where commercially appropriate.
- On suspension, block new restricted operations according to a published policy; do not silently erase or corrupt existing sales, invoices or stock records.
- Preserve authorized read-only access or export/recovery access according to contract and applicable law.
- Restore access after verified payment and entitlement revalidation.
- Define retention and deletion separately from subscription status, with legal review and customer notice.

### 5.4 Plan entitlements

Plans may control branch limits, employee seats, feature availability, storage, online storefront, bulk ordering, custom domains, integrations, support and optional extensions. Entitlements must be enforced server-side and checked at the service boundary, not only in navigation.

Do not finalize sample prices or plan limits in engineering code. Pricing, taxes, billing terms, payment providers and consumer/business contract terms are commercial decisions requiring validation.

## 6. Custom domain and tenant routing flow

```mermaid
flowchart TD
    A[Incoming HTTPS request] --> B[Read normalized host]
    B --> C[Find verified active domain mapping]
    C --> D{Exactly one tenant mapping?}
    D -- No --> E[Reject safely / platform landing page]
    D -- Yes --> F[Load tenant context]
    F --> G[Authenticate user or customer]
    G --> H[Verify membership and tenant status]
    H --> I[Apply entitlements and permissions]
    I --> J[Serve tenant-specific experience]
```

Initial option: provide a platform subdomain automatically. Custom domains are an optional feature after domain ownership verification, DNS instructions, TLS provisioning, renewal monitoring and safe host validation are implemented. Never infer tenant identity from an unverified Host header or a user-editable URL parameter.

## 7. Core operational process flows

### 7.1 Business setup

```mermaid
flowchart TD
    A[Owner signs in] --> B[Complete legal business profile]
    B --> C[Register first branch]
    C --> D[Configure warehouse / default location]
    D --> E[Configure POS terminal and invoice prerequisites]
    E --> F[Invite employees and assign roles]
    F --> G[Configure catalog, units and opening inventory]
    G --> H[Readiness and permission checks]
    H --> I[Start operations]
```

Regulatory setup and invoice activation must follow the separate compliance design and current professional/legal validation. A setup wizard must not imply regulatory authorization merely because fields are completed.

### 7.2 Purchase-to-stock

```mermaid
flowchart LR
    A[Create purchase order] --> B[Review / approval]
    B --> C[Receive goods]
    C --> D[Validate quantities, units and batches]
    D --> E[Post goods receipt]
    E --> F[Inventory service updates stock ledger]
    F --> G[Update purchase / supplier balances]
    G --> H[Audit and reporting]
```

Stock increases at goods receipt, not when a purchase order is merely created or approved.

### 7.3 POS sale

```mermaid
flowchart TD
    A[Cashier opens assigned POS terminal] --> B[Scan / search products]
    B --> C[Server validates price, promotion, tax and stock]
    C --> D[Reserve / validate checkout stock]
    D --> E[Accept payment method or split payments]
    E --> F[Verify required payment evidence / provider result]
    F --> G[Transactional checkout and idempotency check]
    G --> H[Post sale and inventory movement]
    H --> I[Issue applicable receipt / invoice]
    I --> J[Audit, reports and customer receipt]
```

The sale, payment, stock movement and official invoice lifecycle remain separate but linked records with explicit transaction boundaries. Do not post a completed sale merely because an online order was submitted.

### 7.4 Online regular and bulk orders

```mermaid
flowchart TD
    A[Customer selects branch and fulfillment] --> B{Order type}
    B -- Regular --> C[Browse catalog and cart]
    B -- Bulk --> D[Bulk order page / multi-line quantities]
    C --> E[Validate branch eligibility and default selling-location availability]
    D --> F[Submit request for review / quotation]
    E --> G[Checkout / order submission]
    F --> H[Online Order Staff review]
    H --> I[Recheck price, units, stock and preparation capacity]
    I --> J{Customer approval needed?}
    J -- Yes --> K[Send revised quote / request approval]
    K --> L{Customer accepts?}
    L -- No --> M[Revise or cancel request]
    L -- Yes --> N[Confirm order]
    J -- No --> N
    G --> O[Central Order Management]
    N --> O
    O --> P[Transactional reservation at confirmed branch/location]
    P --> Q[Pick and pack]
    Q --> R[Ready for pickup / delivery handoff]
    R --> S[Delivery dispatch or pickup completion]
    S --> T[Complete linked sale/payment according to defined posting event]
```

Policies:
- One fulfillment branch per order in the initial release.
- Customer chooses branch, not internal warehouse.
- Online availability is based on the branch's configured default selling/fulfillment location only. If no valid default location is configured, do not publish branch availability.
- Secondary warehouse stock becomes online-sellable only after a normal audited inventory transfer into the default selling location.
- Available-to-promise must subtract active reservations and exclude expired, damaged, quarantined or otherwise ineligible stock.
- Revalidate cart and stock at checkout; reserve atomically to prevent overselling.
- Bulk submission is a request, not a guarantee of price, stock or immediate reservation. Revised quantities, prices, fees and timing require customer approval.
- The initial 1–2 business-day preparation period is an estimate only, subject to branch capacity, cutoffs and confirmation.
- Phone-assisted ordering is out of initial scope.

### 7.5 Delivery and fulfillment

Central Order Management hands confirmed fulfillment to the existing Delivery/Dispatch domain (ENH-324). Keep one delivery record/system of record. Distinguish estimated arrival, promised window and confirmed courier assignment. Handle delays, cancellation, failed delivery, return-to-origin, missing/damaged items and customer-approved substitutions with status history and audit.

### 7.6 Customization request lifecycle

```mermaid
flowchart TD
    A[Customer submits customization request] --> B[Product / technical assessment]
    B --> C{Already supported configuration?}
    C -- Yes --> D[Configure tenant settings]
    C -- No --> E{Useful to general product?}
    E -- Yes --> F[Product roadmap review]
    E -- No --> G[Paid customization proposal]
    G --> H{Customer approves scope and fee?}
    H -- No --> I[Close / defer request]
    H -- Yes --> J[Design and implement through approved extension points]
    F --> J
    J --> K[Security, tenant-isolation and regression tests]
    K --> L[Release and enable for eligible tenant]
    D --> M[Verify tenant experience]
    L --> M
    M --> N[Document version, support and ownership terms]
```

Do not execute arbitrary customer-supplied Python, Django applications or JavaScript in the shared SaaS runtime. Use approved configuration, versioned extension points and provider adapters. Consider dedicated deployment for exceptional enterprise requirements.

## 8. UI/UX information architecture

### 8.1 Public website and subscription entry

- Home / product overview
- Features and supported industries
- Plans and pricing
- Security and data isolation overview
- Customer stories / help
- Sign in
- Start trial / subscribe

### 8.2 Platform Administration

- Platform dashboard
- Tenants / Business Entities
- Subscription plans and entitlements
- Subscriptions, invoices and payment events
- Domain mapping and verification
- Feature and extension catalog
- Support access requests and audit
- Platform health, jobs and operational alerts

### 8.3 Business Owner Workspace

- Business dashboard
- Business profile and registration
- Stores / branches
- Warehouses / locations
- POS terminals and invoice configuration
- Employees, roles and store assignments
- Catalog, pricing and promotions
- Inventory and purchasing
- Sales, payments and returns
- Online storefront and order management
- Delivery / dispatch
- Expenses and reports
- Branding and appearance
- Custom fields and approved extensions
- Subscription, plan and billing
- Audit logs, help and support

### 8.4 Branch Staff Workspace

Navigation is role- and permission-aware. A cashier should not see finance or tenant administration features; hiding navigation is only a usability measure, while server-side authorization remains mandatory.

### 8.5 Customer Storefront

- Tenant-branded landing page and catalog
- Branch and fulfillment selection
- Product details and cart
- Regular checkout
- Separate Bulk Order entry
- Customer profile and addresses
- Order history and tracking
- Notifications and support

## 9. Low-fidelity UI/UX wireframes

These text wireframes are intentionally low fidelity and implementation-neutral. They define content hierarchy and interaction placement, not final colors, typography or pixel-perfect styling.

### 9.1 Public landing page

```text
+--------------------------------------------------------------------------------+
| BRAND LOGO             Features  Pricing  Industries  Help       [Sign in]    |
+--------------------------------------------------------------------------------+
|                                                                                |
|       Retail operations in one place                                          |
|       POS • Inventory • Purchasing • Branches • Online Orders                  |
|       [Start free trial]       [Explore features]                              |
|                                                                                |
+--------------------------------------------------------------------------------+
|  POS & SALES       INVENTORY        MULTI-BRANCH       ONLINE ORDERING          |
|  Short benefit    Short benefit    Short benefit      Short benefit            |
+--------------------------------------------------------------------------------+
|  HOW IT WORKS:  Sign up -> Set up business -> Invite staff -> Start selling   |
+--------------------------------------------------------------------------------+
|  Plans and pricing                       FAQs / Security / Contact             |
+--------------------------------------------------------------------------------+
|  Footer: Terms • Privacy • Support • Status                                   |
+--------------------------------------------------------------------------------+
```

### 9.2 Subscription signup and onboarding

```text
+--------------------------------------------------------------+
| BRAND                                      Step 1 of 4       |
+--------------------------------------------------------------+
| Create your business workspace                               |
|                                                              |
| Account owner                                                 |
| [ Full name                         ]                        |
| [ Email                             ]                        |
| [ Password                          ]                        |
|                                                              |
| Business information                                          |
| [ Legal / registered business name   ]                        |
| [ Business type  v                  ]                        |
| [ Country / region                  ]                        |
|                                                              |
| Plan: [ Starter v ]   Billing: ( Monthly ) ( Annual )         |
|                                                              |
| [Back]                                      [Continue]        |
+--------------------------------------------------------------+
| Next: verify email -> business details -> plan/payment        |
+--------------------------------------------------------------+
```

### 9.3 Platform administrator dashboard

```text
+--------------------------------------------------------------------------------+
| PLATFORM ADMIN       Search tenants...             Alerts     Admin profile    |
+----------------------+---------------------------------------------------------+
| Overview             | Platform overview                                        |
| Tenants              | +-------------+ +-------------+ +--------------------+ |
| Plans                | | Active      | | Trial       | | Past due           | |
| Subscriptions        | | tenants     | | tenants     | | subscriptions      | |
| Domains              | +-------------+ +-------------+ +--------------------+ |
| Extensions           |                                                         |
| Support access       | Recent tenant activity                                  |
| Audit & security     | Tenant       Plan       Status       Renewal    Action   |
| Platform health      | Business A   Business   Active       Date       View     |
|                      | Business B   Starter    Past due     Date       Review   |
|                      |                                                         |
+----------------------+---------------------------------------------------------+
| Platform health: database • jobs • storage • email • payment callbacks         |
+--------------------------------------------------------------------------------+
```

### 9.4 Store Owner workspace

```text
+--------------------------------------------------------------------------------+
| BUSINESS LOGO  Business A v     Branch: All branches v      Help   Profile     |
+----------------------+---------------------------------------------------------+
| Dashboard            | Good morning, Owner                                     |
| Stores & branches    |                                                         |
| Employees & roles    | Sales summary     Inventory alerts     Orders to review |
| Catalog              | [ KPI cards ]      [ KPI cards ]         [ KPI cards ]   |
| Inventory            |                                                         |
| Purchasing           | Branch performance / recent activity                   |
| POS & sales          |                                                         |
| Online orders        | Tasks requiring attention                              |
| Delivery             |                                                         |
| Reports              |                                                         |
| Settings             |                                                         |
| Customization        |                                                         |
| Subscription         |                                                         |
+----------------------+---------------------------------------------------------+
```

### 9.5 Branding and customization settings

```text
+--------------------------------------------------------------------------------+
| Settings > Appearance                                                          |
+----------------------+---------------------------------------------------------+
| Business profile     | Brand identity                                            |
| Branches             | Logo             [Upload logo] [Preview]                  |
| Employees            | Primary color    [ color control ]                       |
| Roles & permissions  | Accent color     [ color control ]                       |
| POS settings         |                                                         |
| Appearance           | Storefront appearance                                     |
| Custom fields        | Banner           [Choose image]                           |
| Extensions           | Theme            [Standard v]                             |
|                      |                                                         |
|                      | Dashboard layout  [Configure widgets]                    |
|                      | POS layout        [Supported layouts v]                  |
|                      |                                                         |
|                      | [Cancel]                                  [Save changes] |
+----------------------+---------------------------------------------------------+
| Note: only supported settings are configurable; permissions and validation    |
| remain enforced by the server.                                                |
+--------------------------------------------------------------------------------+
```

### 9.6 Online Order Staff work queue

```text
+--------------------------------------------------------------------------------+
| ONLINE ORDERS   Branch: Branch 01 v    Search order/customer...                 |
+----------------------+---------------------------------------------------------+
| New / review         | Filters: [Regular/Bulk v] [Age v] [Assigned to v]        |
| Awaiting customer    |                                                         |
| Confirmed            | Order   Type     Customer    Age     Status       Open   |
| Preparing            | #1042   Regular  Customer A  12m     Review       [>]    |
| Ready                | #1043   Bulk     Customer B  1h      Quote needed [>]    |
| Exceptions           | #1044   Regular  Customer C  2h      Preparing    [>]    |
|                      |                                                         |
+----------------------+---------------------------------------------------------+
| Order detail: items • units • price • stock check • address • fulfillment      |
| Actions: [Request changes] [Send quote] [Confirm] [Assign] [Reject with reason]|
+--------------------------------------------------------------------------------+
```

### 9.7 Customer storefront and bulk order

```text
+--------------------------------------------------------------------------------+
| BUSINESS BRAND       Search products...                Account   Cart (2)       |
+--------------------------------------------------------------------------------+
| Deliver to: [Address / location]   Branch: [Eligible branch v]                 |
| Fulfillment: (Delivery) (Pickup)                                               |
+--------------------------------------------------------------------------------+
| Shop categories     Featured products / offers                                 |
| [Category list]     [Product card] [Product card] [Product card]               |
|                                                                                |
| [Regular shopping]                         [Place a bulk order]                 |
+--------------------------------------------------------------------------------+
| Bulk order page:                                                               |
| Product / SKU       Unit       Quantity       Notes                            |
| [Search product]    [Case v]   [     ]        [Optional]                       |
| [Search product]    [Piece v]  [     ]        [Optional]                       |
| [Add another line]  [Upload CSV template]                                      |
| [Submit for quotation / review]                                                |
+--------------------------------------------------------------------------------+
```

### 9.8 Responsive/mobile behavior

- Convert desktop side navigation into a collapsible drawer; retain a clear branch/context indicator.
- Keep primary actions reachable and avoid horizontal scrolling for core workflows.
- POS must prioritize barcode/search, cart visibility, totals and payment actions.
- Order processing should show status, customer, fulfillment and next action without hiding exception warnings.
- Tables may become stacked cards with key fields and contextual actions.
- Preserve accessible labels, keyboard operation, visible focus, contrast and clear validation errors.

## 10. UX standards and design system

- Use consistent page structure: page title, context/breadcrumb, primary action, filters, content, pagination and feedback.
- Keep business/branch context visible on every operational page.
- Use status text plus color/icon; never communicate status by color alone.
- Use confirmation for destructive or financially significant actions and explain consequences.
- Display server validation errors beside relevant fields and preserve safe user input.
- Provide empty, loading, success, error, permission-denied and offline/timeout states.
- Design desktop-first for back-office work but test tablet and mobile layouts, especially POS and order processing.
- Use accessible semantic HTML, keyboard navigation, focus management and sufficient contrast.
- Avoid exposing internal warehouse details, cost prices, private payment proofs or another customer's data to public storefront users.

## 11. Non-functional architecture requirements

### Security and privacy
Tenant isolation, least privilege, secure sessions, CSRF protection, secure file delivery, audit history, secret management, TLS, rate limiting and privacy-aware data retention.

### Reliability and consistency
Transactional stock reservation and checkout, idempotent payment callbacks and background jobs, retry-safe provisioning, explicit order state transitions, database constraints and reconciliation workflows.

### Performance and scale
Measure query count and latency, index tenant/branch filters, paginate large lists, avoid N+1 queries, move slow work to background jobs, monitor queue depth and database utilization. Scale application workers, database capacity and storage based on observed metrics rather than assuming a shared platform will overload.

### Operations
Automated backups with restore tests, centralized logs, health checks, alerting, migration discipline, deployment rollback and documented incident response.

### Extensibility
Versioned service contracts, feature entitlements, configuration schemas, adapter interfaces, compatibility policy and automated tenant-isolation regression tests.

## 12. Implementation roadmap and dependencies

| Phase | Workstream | Exit criteria |
|---|---|---|
| 0 | Confirm domain model and business ownership rules | BusinessEntity-to-tenant mapping and multi-legal-entity policy decided |
| 1 | Tenant isolation foundation | Query/service scoping, owner boundary, employee branch assignments and cross-tenant tests |
| 2 | Tenant onboarding and platform administration | Idempotent provisioning, tenant lifecycle, platform roles and audit |
| 3 | Subscription and entitlements | Plan model, subscription state machine, verified payment events and server-side feature checks |
| 4 | Domain mapping | Platform subdomains, custom-domain verification and TLS lifecycle |
| 5 | Core retail operations hardening | Branch-scoped catalog, inventory, purchasing, POS, sales, reports and compliance |
| 6 | Central Order Management | Regular and bulk orders, online staff queue, reservation and customer approval |
| 7 | Branding and UI configuration | Safe tenant branding, supported layouts, dashboard preferences |
| 8 | Approved extensions and integrations | Versioned interfaces, permission model, test and release governance |
| 9 | Production operations and pilot | Backups, monitoring, security review, support process, pilot feedback and load tests |
| 10 | User manuals and training | Role-specific guides match the released UI and verified workflows |

Dependencies matter: do not implement custom-domain routing before tenant identity is secure; do not enforce subscription feature limits before the entitlement model is agreed; do not build advanced extensions before stable service boundaries exist.

## 13. Acceptance and review checklist

- [ ] Every tenant-owned record has an unambiguous tenant relationship or a documented safe derivation.
- [ ] Store Owner can administer all branches in their own BusinessEntity only.
- [ ] Staff access is restricted to active assigned branches.
- [ ] Super Administrator platform operations are separate from tenant-owner operations.
- [ ] Subscription entitlements are checked server-side.
- [ ] Subscription suspension preserves records and follows published recovery policy.
- [ ] Domain routing rejects unknown, unverified and ambiguous mappings.
- [ ] Regular and bulk online orders use one central Order Management lifecycle.
- [ ] Online stock availability follows the default selling-location policy.
- [ ] Inventory and payment services remain the sources of truth.
- [ ] Customizations cannot bypass permissions, validation, audit or tenant isolation.
- [ ] Core screens have desktop/mobile wireframes and accessibility review.
- [ ] Tests cover tenant isolation, branch access, idempotency, concurrency and failure recovery.
- [ ] Documentation clearly labels planned, in-progress and implemented functionality.

## 14. Future User Manual structure

The user manual should be written and screenshot-verified after each major workflow is stable, then consolidated for release. Maintain separate role-based guides:

1. Getting started: sign-in, password recovery, account security and help.
2. Business Owner guide: business profile, branches, warehouses, terminals and employees.
3. Store Manager guide: daily operations, approvals, inventory and reporting.
4. Cashier guide: opening POS, scanning, checkout, split payments, receipts, holds, returns and shift/day-end procedures.
5. Inventory guide: receiving, stock movements, transfers, counts, expiry and adjustments.
6. Purchasing guide: suppliers, purchase orders, approvals, receiving, payments and returns.
7. Online Order Staff guide: regular/bulk queue, quotations, customer approval, picking, packing and dispatch handoff.
8. Customer guide: account, branch selection, shopping, bulk requests, payment, pickup/delivery and order tracking.
9. Subscription and billing guide: plans, renewal, payment failures, suspension and domain management.
10. Customization guide: branding, supported settings, feature availability and extension requests.
11. Troubleshooting and FAQ: common errors, recovery, support escalation and data/privacy questions.

Each procedure should include: purpose, required permission, prerequisites, numbered steps, expected result, screenshots from the released interface, warnings/edge cases and related FAQ. Never publish screenshots containing real customer data, credentials, payment evidence or confidential business information.

## 15. Related documentation and status

- Product requirements and end-to-end journeys: [END_TO_END_PRODUCT_JOURNEY_AND_USER_STORIES.md](END_TO_END_PRODUCT_JOURNEY_AND_USER_STORIES.md).
- Development and architecture roadmap: [PROJECT_ARCHITECTURE_AND_DEVELOPMENT_ROADMAP.md](PROJECT_ARCHITECTURE_AND_DEVELOPMENT_ROADMAP.md).
- Enhancement status: [ENHANCEMENT_BACKLOG.md](../ENHANCEMENT_BACKLOG.md).

This specification records the agreed target direction. It does not claim that multi-tenant SaaS provisioning, subscription billing, custom-domain routing, customization controls or the wireframed screens are already implemented. Implementation status remains governed by the enhancement backlog and verified tests.
