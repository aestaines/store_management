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
