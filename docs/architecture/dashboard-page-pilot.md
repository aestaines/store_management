# Dashboard page authorization pilot

Status: proposed implementation boundary; not activated.

## Current implementation

The dashboard index uses personnel_or_legacy and accounts.view_dashboard.
Restricted personnel receive a cashier template with own sales from user.store
and a legacy use_pos capability. Platform administrators receive platform
business/subscription/registration/billing counts. Other users receive a
dashboard with legacy permission and module readiness checks.

## Pilot boundary

- Keep platform dashboard separate from tenant authorization.
- Require dashboard.home and a validated active workspace branch for tenant access.
- Initially render a minimal tenant dashboard for the pilot. Do not reuse the
  legacy broad dashboard context or infer access to other modules.
- Use the selected validated branch, not the user's primary branch or submitted IDs.
- Resolve POS link independently through pos.checkout and only expose it once
  its backend authorization has been reviewed and enabled.
- Own-sales widgets require a separately reviewed sales access decision;
  dashboard.home alone must not query or expose sales records.
- Branch-wide sales totals, best sellers, category charts, expense totals,
  inventory movements, stock status and valuation remain outside the initial pilot.
  Review their page mappings and record scope before enabling each widget.
- Inventory valuation and financial summaries require dedicated sensitive
  page review; ordinary inventory access must not implicitly grant cost disclosure.
- No legacy fallback for a denied pilot request. Preserve existing production
  behavior until the pilot is explicitly activated.

## Acceptance

Verify owner, administrator and personnel access; missing or revoked page grants;
inactive identity/branch, foreign workspace, subscription suspension; no sales,
expense or inventory queries in the minimal pilot; no unreviewed links; and
unchanged platform dashboard. Verify direct URL and sidebar decisions agree.
