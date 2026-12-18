# ENH-322 — Administration and Settings refinements

Approved 2026-12-17. Implementation backlog; not a claim of completed tenant isolation.

## Business administration
- Retain platform Super Administrator; represent Business Administrator authority by active business-specific membership, not unrestricted global permissions.
- Separate platform Users/Roles from business user management. Include owners, delegates and personnel with distinct membership and login statuses. Preserve shared identities and independent branch access.
- Owner/platform appoint or remove delegates; delegates cannot appoint delegates or transfer ownership.
- Restrict global identity mutations and role editing to platform administration; migrate legacy callers and test authorization before activating personnel.
- Secure pending-to-active and inactive-to-active workflows; never infer activation from historical inactive records.

## One Business Users workspace

Use **Business Users** in the Administration menu. The **Directory** shows one row per person and business, including both staff and administrative responsibilities. Select a business and apply the filter to carry that business across tabs.

- **Administrators** shows the primary owner and delegates. Multiple delegates can serve the same business. Only one person is the primary owner. Each delegate keeps separate grants per business.
- **Personnel** manages staff profiles, employment status and branch assignments. Removing administrative authority does not end employment.
- Platform Users and Platform Roles remain separate because they affect shared identities and system-wide permissions.

## Appointing a business administrator today

Use this appointment when the owner wants someone else to handle day-to-day administration. A Store Manager runs assigned branches. A Business Administrator can oversee the business within delegated permissions. One person may hold both responsibilities independently.

1. Sign in as the primary owner or a platform superuser. Open **Business Users → Administrators**, choose the correct business and select **Add administrator**.
2. Search for the existing account by username, name, email or employee ID. Owners can select active personnel of that business with active logins. The platform selector can also find other active, non-superuser accounts. Verify the identity and business before confirming. The primary owner and current active administrators are excluded.
3. Select **Confirm appointment**. Open **Manage permissions** beside the administrator and grant only the duties the owner approved. Appointment leaves global roles, ownership and branch assignments unchanged.
4. Verify access with the delegate's own login before the owner steps away. Check an allowed task, a denied task and the business boundary. Review branch and POS access separately. Some modules still use legacy permission checks. A permission listed in the catalog does not guarantee that every related screen enforces it.

**If the person has no account**, the current appointment form cannot create one. Creating a personnel record starts a pending account with login disabled. Assigning a branch alone does not activate it. Do not use an owner account, share credentials or elevate the person to platform superuser as a workaround.

## Platform and business responsibilities

| Decision | Responsible person |
|---|---|
| Set up a client | The Super Administrator assigns the primary Store Owner and helps establish the initial Store Manager for the correct business and branches. |
| Decide who can act for the owner | The primary owner appoints the delegate and sets permission limits. Platform intervention is reserved for authorized setup or recovery. |
| Run daily operations while the owner is away | The Business Administrator manages people, transactions and exceptions within granted duties. Routine work should not require a platform ticket or a daily owner login. |
| Run a branch | The Store Manager supervises assigned branches. This role alone confers no business-wide delegation. |
| Handle platform issues | The Super Administrator handles global roles, account recovery and incidents requiring platform authority. Record the reason and affected business for exceptional intervention. |

For example, an owner can delegate personnel management, returns approval and sales reporting while retaining pricing decisions. The delegate must be unable to change prices, appoint another administrator or open a different business without independent authorization.

## Proposed new-account workflow

This is a delivery requirement. The current page offers existing-account selection only.

1. In **Business Users**, choose the business and select **Business Administrator** as the business responsibility. Offer **Select existing account** and **Invite new administrator**. Use the existing appointment service once eligibility is verified. Do not require a second appointment in another module. Show the business and primary owner throughout. Explain why a pending account cannot be appointed.
2. Let the owner specify the person and delegated duties without choosing a global owner or manager role. Reuse an existing identity through verified acceptance without revealing accounts in other businesses. Keep the invitation pending with no access until acceptance.
3. On acceptance, verify identity, invitation validity, business status and the appointing user's authority. Record the appointment and grants together. Do not create a branch assignment, employee record or POS access solely because someone is an administrator.
4. Verify that an administrator can complete delegated tasks with the owner signed out. Test cancellation, expiration, repeated acceptance and revocation. Removing delegation must end that business's administrative access while preserving independent employment, branch assignments and other businesses' memberships.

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
