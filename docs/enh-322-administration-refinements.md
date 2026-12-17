# ENH-322 — Administration and Settings refinements

Approved 2026-12-17. Implementation backlog; not a claim of completed tenant isolation.

## Business administration
- Retain platform Super Administrator; represent Business Administrator authority by active business-specific membership, not unrestricted global permissions.
- Separate platform Users/Roles from business user management. Include owners, delegates and personnel with distinct membership and login statuses. Preserve shared identities and independent branch access.
- Owner/platform appoint or remove delegates; delegates cannot appoint delegates or transfer ownership.
- Restrict global identity mutations and role editing to platform administration; migrate legacy callers and test authorization before activating personnel.
- Secure pending-to-active and inactive-to-active workflows; never infer activation from historical inactive records.

## Shared user selection
- Reusable searchable, keyboard-accessible, mobile-friendly selector with server-side pagination.
- Full Name - username, authorized personnel photo or default avatar; search name, username, employee ID and email.
- Apply to owner assignment, administrator appointment, owner filtering and other user-related selectors. Historical filters may include inactive identities where appropriate.
- Enforce eligibility and tenant scope on search, photo retrieval and submitted IDs; never expose foreign directory records.

## Settings tabs
- Registered Business: platform-only searchable owner filter, including Unassigned; business search/status, total branch count with active/inactive breakdown and filtered branch drill-down.
- Store/Branches: business/search/status filters; active personnel / currently assigned personnel count, distinct per branch. Active requires active user, active staff membership and lifecycle, active branch assignment in same business. Do not count administrators without staff membership as personnel. Business-wide totals deduplicate across branches. Drill down to scoped personnel.
- Warehouses/Locations and POS Terminals: dependent business and branch filters, name/code search, status filter.
- All four tabs: sortable columns, independent filter state, clear filters, page sizes 10/25/50/100 (default 10), reset page on filter change, preserve filters across pagination.
- Query only selected tab; database-level pagination and aggregate counts; retain existing registration fields, verification, attachments and actions.
- Platform can see all registered businesses; owners and delegates only authorized businesses. Owner filter is platform-only. Enforce scope on direct URLs, forms, counts, search, exports and document access; hiding controls alone is insufficient.

## Delivery sequence
1. Business user directory foundation (PR 35).
2. Business-specific authority and platform endpoint restrictions.
3. Shared user selector and consistent display.
4. Settings isolation and tab refinements.
5. Secure account lifecycle and operational isolation; do not enable production access until all required authorization controls are enforced.
6. Regression, manual acceptance, FAQ and user documentation.

No schema or production data changes are authorized by this document alone.

## Approved clarification — delegated business operations (2026-12-17)

Business Administrator is the owner's authorized operational and administrative representative, not merely a user-account administrator. The owner may rarely log in. An administrator may manage multiple explicitly authorized businesses, with independently configurable permissions per business.

- Business-wide oversight may cover settings, branch/warehouse/terminal registration, personnel and staff permissions, inventory adjustments/transfers, purchasing, suppliers, sales, returns/refunds, pricing, promotions, expenses, payment verification, financial and operational reports, X/Z readings and audit review. Regulatory actions require specific authorization and applicable compliance checks.
- Business-wide management and approval actions use business membership plus action-specific permission and target tenant validation. They must not require an operational assignment to every branch merely to review or administer that business.
- Personally operating POS requires an authorized active branch assignment, valid primary store, terminal access and POS permission. Other personal branch operational actions must follow their explicit operational access policies.
- Owner retains administrator appointment/removal, maximum delegated authority, ownership transfer, permanent closure/deletion requests and sensitive subscription/contractual decisions. Delegates cannot escalate their own privileges or grant permissions exceeding their authority.
- Revocation in one business must not disable independent memberships or global login. Audit actor, business, branch where applicable, action and changes. Do not allow cross-tenant access through reports, exports, selectors, direct URLs or services.
- Implement configurable tenant-specific permissions before granting these operational capabilities; existing membership alone does not authorize unrestricted transactions. Preserve existing controls for approvals, closed periods, stock integrity, invoice allocation and transaction history. Management does not imply editing finalized transactions directly.
- Store Manager remains branch-scoped. Super Administrator remains platform authority; platform operational support should be explicitly authorized and audited.

Acceptance tests must cover a single administrator with different grants in two businesses, denial in a third, permission revocation, no self-escalation, owner-only actions, business-wide reporting without POS assignment, and POS denial without valid branch assignment. This is approved policy, not a claim that the permission layer is implemented.
