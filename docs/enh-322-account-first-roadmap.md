# ENH-322 — Account-first delivery roadmap
Approved direction: 2026-12-18. This is a requirements and sequencing document, not a claim of implementation. It supersedes conflicting delivery sequencing in earlier ENH-322 plans.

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
