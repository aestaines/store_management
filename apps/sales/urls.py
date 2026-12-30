from django.urls import path

from apps.core.page_registry import page_for_route
from apps.core.store_sales import PAGES, sales_view

from . import kiosk, views, drawer_activity, live_pos, kitchen
from . import terminal_views, shifts, drawers, readings, collections, collection_reviews, deposits, pickups, outstanding, drawer_limits
from . import invoice_series_views, workspace_approvals, workspace_receipts

app_name = "sales"

def sales_path(pattern, view, *, name):
    route = "sales:" + name
    from apps.core import store_pos
    definition = page_for_route(route)
    if definition and definition.key in PAGES:
        view = sales_view(route, view)
    if route in store_pos.ROUTES:
        view = store_pos.guard(route, view)
    return path(pattern, view, name=name)


urlpatterns = [
    path("kiosk/", kiosk.screen, name="kiosk"),
    path("kiosk/manage/", kiosk.manage, name="kiosk_manage"),
    path("kitchen/", kitchen.queue, name="kitchen"),
    path("kitchen/<int:pk>/prepare/", kitchen.queue, name="kitchen_prepare"),
    path("kitchen/<int:pk>/claim/", kitchen.queue, name="kitchen_claim"),
    path("cash-drawers/live/", live_pos.dashboard, name="live_pos"),
    path("cash-drawers/history/", drawer_activity.archive, name="drawer_activity"),
    path("cash-drawers/<int:pk>/limits/", drawer_limits.configure, name="drawer_limits"),
    path("cash-drawers/alerts/", drawer_limits.refresh, name="drawer_alerts"),
    path("cash-drawers/<int:pk>/collect/", pickups.page, name="drawer_pickup"),
    path("cash-drawers/outstanding/", outstanding.report, name="outstanding_cash"),
    path("cash-drawers/deposits/", deposits.index, name="cash_deposits"),
    path("cash-drawers/collections/reviews/", collection_reviews.review, name="collection_reviews"),
    path("cash-drawers/collections/", collections.inbox, name="cash_collections"),
    path("cash-drawers/<int:pk>/history/", drawers.history, name="drawer_history"),
    path("cash-drawers/<int:pk>/readings/", readings.terminal, name="terminal_readings"),
    path("cash-drawers/readings/<int:pk>/", readings.copy, name="reading_copy"),
    path("cash-drawers/", drawers.monitor, name="cash_drawers"),
    path("cash-drawers/review/", drawers.review, name="drawer_review"),
    path("<int:pk>/receipt-copy/", workspace_receipts.dispatch, name="receipt_copy"),
    path("<int:pk>/receipt-reprint/", workspace_receipts.dispatch, name="receipt_reprint"),
    path("<int:pk>/invoice-pdf/", workspace_receipts.dispatch, name="invoice_pdf"),
    path("approvals/", workspace_approvals.dispatch, name="approvals"),
    path("approvals/new/", workspace_approvals.dispatch, name="approval_new"),
    path("approvals/<int:pk>/edit/", workspace_approvals.dispatch, name="approval_edit"),
    path("approvals/<int:pk>/series/", workspace_approvals.dispatch, name="approval_series"),
    path("approvals/<int:pk>/<str:action>/", workspace_approvals.dispatch, name="approval_action"),
    sales_path("pos/", views.pos, name="pos"),
    sales_path("api/invoice-series/terminals/", invoice_series_views.invoice_series_terminal_options, name="api_invoice_series_terminal_options"),
    sales_path("invoice-series/", invoice_series_views.invoice_series_list, name="invoice_series_list"),
    sales_path("invoice-series/new/", invoice_series_views.invoice_series_create, name="invoice_series_create"),
    sales_path("invoice-series/<int:pk>/", invoice_series_views.invoice_series_detail, name="invoice_series_detail"),
    sales_path("invoice-series/<int:pk>/edit/", invoice_series_views.invoice_series_edit, name="invoice_series_edit"),
    sales_path("invoice-series/<int:pk>/action/<str:action>/", invoice_series_views.invoice_series_action, name="invoice_series_action"),
    sales_path("invoice-series/<int:pk>/replacement/", invoice_series_views.invoice_series_replacement, name="invoice_series_replacement"),
    sales_path("api/shift/", shifts.dispatch, name="api_shift"),
    sales_path("api/terminals/", terminal_views.api_terminal_options, name="api_terminal_options"),
    sales_path("api/terminals/acquire/", terminal_views.api_terminal_acquire, name="api_terminal_acquire"),
    sales_path("api/terminals/heartbeat/", terminal_views.api_terminal_heartbeat, name="api_terminal_heartbeat"),
    sales_path("api/terminals/release/", terminal_views.api_terminal_release, name="api_terminal_release"),
    sales_path("api/lookup/", views.api_lookup, name="api_lookup"),
    sales_path("api/search/", views.api_search, name="api_search"),
    sales_path("api/preview/", views.api_preview, name="api_preview"),
    sales_path(
        "api/payment-proof/upload/",
        views.api_payment_proof_upload,
        name="api_payment_proof_upload",
    ),
    sales_path("api/checkout/", views.api_checkout, name="api_checkout"),
    sales_path("api/hold/", views.api_hold, name="api_hold"),

    sales_path("held/", views.hold_list, name="hold_list"),
    sales_path("held/<int:pk>/resume/", views.hold_resume, name="hold_resume"),
    sales_path("held/<int:pk>/discard/", views.hold_discard, name="hold_discard"),

    sales_path("payment-proofs/", views.payment_proof_list, name="payment_proof_list"),
    sales_path(
        "payment-proofs/<int:pk>/image/",
        views.payment_proof_image,
        name="payment_proof_image",
    ),
    sales_path(
        "payment-proofs/<int:pk>/approve/",
        views.payment_proof_approve,
        name="payment_proof_approve",
    ),
    sales_path(
        "payment-proofs/<int:pk>/reject/",
        views.payment_proof_reject,
        name="payment_proof_reject",
    ),
    sales_path(
        "payment-proofs/<int:pk>/",
        views.payment_proof_detail,
        name="payment_proof_detail",
    ),

    sales_path("", views.sale_list, name="sale_list"),
    sales_path("<int:pk>/", views.sale_detail, name="sale_detail"),
    sales_path("<int:pk>/receipt/", views.receipt, name="receipt"),

    sales_path("returns/", views.return_list, name="return_list"),
    sales_path("returns/start/", views.return_start, name="return_start"),
    sales_path("returns/<int:pk>/", views.return_detail, name="return_detail"),
    sales_path("<int:pk>/return/", views.return_create, name="return_create"),
]
