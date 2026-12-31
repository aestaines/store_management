# Store Management release checklist

Use a disposable staging business and test devices. Keep email, payment and printing integrations pointed at test destinations. Record the build, date, branch, tester and reference numbers for each exercise. Do not upload customer details or private payment images to the test log.

## Automated checks

From the repository root, use the project's environment with a migrated MySQL or MariaDB development database, Django test database privileges and Playwright Chromium installed. Run the following in PowerShell.

```powershell
python scripts/test_store_release.py
```

The runner stops on failure. It checks Django configuration, migration files and the configured schema, then runs the transaction tests against a separate MySQL-compatible test database and browser tests against SQLite. Keep the default Django test database name reserved for tests. A skipped database race test does not establish that locking works. Review the test output for skips.

To check an existing installation without running the test suite, run these commands using the intended environment.

```powershell
python manage.py check_store_release
python manage.py migrate --plan
python manage.py check_tenant_readiness
python manage.py check --deploy
```

- Resolve any missing columns, unapplied migrations or invalid tenant assignments before rollout. Confirm the database name first. A missing stock count column despite an applied migration needs a schema comparison with a fresh database at the same revision. Do not fake migrations.
- Use a utf8mb4 database and text columns for peso amounts and product names. Changing the database default alone leaves existing columns unchanged. Test conversions against a restored copy, including indexes and unique codes.
- The database check covers model column presence, character sets and migration state. It does not validate every index, trigger, data type or ledger balance.
- Set `APP_ENV=production`, `DJANGO_DEBUG=False`, `OTP_TEST_BYPASS=False`, a unique secret, actual email delivery and `USE_HTTPS=True` on the deployed HTTPS host. Load local files with `python manage.py collectstatic --noinput` during deployment.
- Set `DJANGO_ALLOWED_HOSTS` to the exact hostnames without schemes or ports. Localhost and loopback are the defaults. Add a development tunnel explicitly if needed. Only use `DJANGO_CSRF_TRUSTED_ORIGINS` for intended cross-origin submissions, with scheme and any nonstandard port. Same-origin forms need no entry.
- Set `DJANGO_TRUST_PROXY_SSL_HEADER=True` when a trusted TLS terminator strips incoming proxy headers, sets X-Forwarded-Proto and is the only route to Django. Verify login, HTTPS redirects and CSRF submission through the intended proxy. Review HSTS subdomains and preload with the domain administrator before enabling either.

## Recovery rehearsal

1. Record the app revision, database engine/version, settings sources, migration plan, last receipt per terminal, outstanding supplier balances, drawer totals and stock by SKU, warehouse and batch. Pause writes and background workers for a consistent database and upload snapshot.
2. Use a supported database backup tool for the deployed engine. For an offline physical snapshot, shut down the dedicated database cleanly first and copy the complete data directory. Never copy live InnoDB files individually. Capture `media`, `private_uploads` and any external file storage at the same checkpoint. Protect credentials separately. Restrict backup access and keep an encrypted copy off the store computer.
3. Restore into an isolated compatible database and separate storage paths with outbound jobs disabled. Never overwrite the live database during the drill. Check file integrity, row counts, migrations, payment totals and stock against the checkpoint. Open a sample image and authorized proof, then verify a different business cannot access it.
4. Rehearse rollback before deploying schema changes. If sales have resumed, preserve all new transactions and reconcile receipt and invoice sequences before any recovery. Do not roll back to an older snapshot over newer sales. Record downtime, recovery time and who authorized reopening.

## User acceptance in a test branch

| Operator | Exercise | Pass condition |
|---|---|---|
| Buyer and approver | Order 10 units, submit, approve independently, receive 4 then 6 with valid batch dates | Only received units enter stock. The remaining quantity changes from 6 to 0. A repeated submission adds nothing. |
| Cashier | Start with a counted float, sell two units, retry the same payment and return one resellable unit | One receipt and one payment. Stock from the 10-unit delivery ends at 9 after approval and restock. |
| Two cashiers | At two terminals, attempt to buy the same final unit with negative stock disabled | One sale succeeds. The other leaves no payment or inventory deduction. |
| Supervisor | Review refund, cash in/out, collection and handover, then close and compare X and Z readings | Actual cash matches opening plus net cash sales and cash in, less payouts and collections. Digital payments stay separate. A discrepancy remains visible for review. |
| Inventory staff | Save a large count, pull out a specific lot, check available stock and expiry | Other lots are unchanged. An approved adjustment appears once in the ledger. |
| Owner and personnel | Switch branches, reopen an old tab, revoke a grant and inspect pending actions | Stale writes fail. Personal receipts, approvals, dashboards and exports obey current grants and branch scope. |
| Super Admin | Review registrations, subscriptions, billing and renewal links | Platform administration shows no tenant POS amounts. |
| Accountant | Compare sales, discounts, returns, cash, costs and expenses with reports over two dates | Explain returns on their refund date and verify filtered CSV and Excel totals across all pages. |
| Café and kitchen | Order a featured recipe on the kiosk, pay, prepare all lines, claim and reprint | Only paid orders enter preparation. Ingredient stock changes once. Verify the physical printer, paper width and cut. |
| Store manager | On actual devices, check phone, tablet, POS and customer displays in both themes | Amounts and badges are legible. Buttons remain reachable. Verify scanner, printer, drawer, connection recovery and terminal handover. |

Keep the release on hold for unexplained financial differences, duplicate transactions, cross-business visibility, failed recovery or missing required device workflows. Record remaining issues and get the store manager's acceptance before production rollout.
