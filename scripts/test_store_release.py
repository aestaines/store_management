"""Run the focused store acceptance suite with the project's Python interpreter."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DATABASE_CASES = [
    "apps.core.test_store_release",
    "apps.sales.tests.test_checkout_races",
    "apps.sales.tests.test_sales.StockEffectTests",
    "apps.sales.tests.test_sales.ReturnTests",
    "apps.sales.tests.test_sales.HoldTests",
    "apps.sales.tests.test_sales.PosViewTests.test_checkout_api_is_idempotent_and_server_priced",
    "apps.sales.tests.test_invoice_concurrency",
    "apps.sales.test_deposits",
    "apps.core.test_store_pos.DrawerHistoryTests.test_closed_history_filters_pagination_and_tenant_scope",
    "apps.core.test_store_pos.TerminalSnapshotTests.test_offsetting_cent_errors_and_split_payments",
    "apps.core.test_store_sales.StoreSalesTests.test_independent_return_and_single_posting",
    "apps.core.test_store_inventory.StoreInventoryTests.test_count_large_sheet_uses_one_field_and_handles_missing_script",
    "apps.core.test_store_inventory.StoreInventoryTests.test_lot_pullout_never_spills_into_another_batch",
    "apps.core.test_store_purchasing.PurchasingTests.test_submit_independent_approval_and_partial_receiving",
    "apps.core.test_store_purchasing.PurchasingTests.test_planning_checks_access_groups_drafts_and_rechecks_open_orders",
]
DATABASE_CASES.extend("apps.core.test_store_pos.StorePosTests.test_" + name for name in (
    "store_cycle_receiving_to_verified_sale_and_partial_return", "shift_permissions_and_cash_cycle",
    "terminal_readings_reconcile_each_sale_before_close", "lease_cash_checkout_retry_and_revoke",
    "invoice_failures_roll_back_checkout", "owner_second_business_checkout_uses_selected_business_only",
    "switch_and_stale_tab_are_denied", "cash_payout_requires_approval_and_current_drawer",
))
DATABASE_CASES.extend("apps.core.test_store_reports.StoreReportsTests.test_" + name for name in (
    "movement_report_reaches_oldest_record_after_five_thousand", "checkout_and_later_refunds_reconcile_by_period",
    "velocity_days_returns_and_replenishment", "expiry_window_and_writeoffs_follow_branch",
    "report_search_sort_pages_keep_lot_actions_and_export_all_matches",
))
BROWSER_CASES = ["browser_tests.smoke.BrowserSmokeTests.test_" + name for name in (
    "checkout_print_returns_to_pos_only_for_new_sales", "pos_compact_discounted_rows_and_details",
    "recipe_editor", "kitchen_preparation_and_pickup", "kiosk_featured_menu", "touch_order_and_promotion_picker",
)]


def run(*args, **settings):
    result = subprocess.run(
        [sys.executable, "manage.py", *args], cwd=ROOT, env={**os.environ, **settings}
    )
    if result.returncode:
        # Django already printed the failure. Propagate its exit code without a second traceback.
        raise SystemExit(result.returncode)


if __name__ == "__main__":
    run("check")
    run("makemigrations", "--check", "--dry-run")
    run("check_store_release")
    # Django creates separate test databases. Keep the actual deployment untouched.
    run("test", *DATABASE_CASES, "-v2", DB_ENGINE="mysql", USE_HTTPS="false")
    run("test", *BROWSER_CASES, "-v2", DB_ENGINE="sqlite", USE_HTTPS="false")
