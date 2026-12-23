# Dashboard PBAC local acceptance

Date: 2026-12-23
Implementation: PR #143, squash commit 22678b891c55c6acd4f6bf218232befb8b601966.

Local tester reported 26/26 passed, zero failed or pending:

- Business Owner: 4/4 (login, sidebar, selected branch, saved permission persistence).
- Cashier: 8/8 (login, granted sidebar and page, revoke, hidden sidebar, direct URL 403, restore grant and access).
- Personnel override: 4/4 (deny saved, hidden sidebar and direct URL 403, inherit saved, restored access).
- Business Administrator: 4/4 (default deny, grant, access, revoke).
- Super Administrator: 2/2 (platform dashboard and administration unchanged).
- UI/regression: 4/4 (light, dark, mobile, unrelated menus/functions).

Local registry: 58 pages, 184 routes, one active page dashboard.home, 57 inactive. Repeat synchronization reported zero changes. These are user-reported local results, not independently observed browser execution.

Scope: Dashboard only. Keep other pages inactive until individual review. Next proposed batch: Catalog tenant isolation and page authorization, including separate reference settings and restricted product cleanup. No production activation or legacy permission retirement is implied by this acceptance.
