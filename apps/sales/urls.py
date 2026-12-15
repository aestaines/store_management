from django.urls import path

from . import views
from . import terminal_views
from . import invoice_series_views

app_name = "sales"

urlpatterns = [
    path("pos/", views.pos, name="pos"),
    path("api/invoice-series/terminals/", invoice_series_views.invoice_series_terminal_options, name="api_invoice_series_terminal_options"),
    path("invoice-series/", invoice_series_views.invoice_series_list, name="invoice_series_list"),
    path("invoice-series/new/", invoice_series_views.invoice_series_create, name="invoice_series_create"),
    path("invoice-series/<int:pk>/", invoice_series_views.invoice_series_detail, name="invoice_series_detail"),
    path("invoice-series/<int:pk>/edit/", invoice_series_views.invoice_series_edit, name="invoice_series_edit"),
    path("invoice-series/<int:pk>/action/<str:action>/", invoice_series_views.invoice_series_action, name="invoice_series_action"),
    path("invoice-series/<int:pk>/replacement/", invoice_series_views.invoice_series_replacement, name="invoice_series_replacement"),
    path("api/terminals/", terminal_views.api_terminal_options, name="api_terminal_options"),
    path("api/terminals/acquire/", terminal_views.api_terminal_acquire, name="api_terminal_acquire"),
    path("api/terminals/heartbeat/", terminal_views.api_terminal_heartbeat, name="api_terminal_heartbeat"),
    path("api/terminals/release/", terminal_views.api_terminal_release, name="api_terminal_release"),
    path("api/lookup/", views.api_lookup, name="api_lookup"),
    path("api/search/", views.api_search, name="api_search"),
    path("api/preview/", views.api_preview, name="api_preview"),
    path(
        "api/payment-proof/upload/",
        views.api_payment_proof_upload,
        name="api_payment_proof_upload",
    ),
    path("api/checkout/", views.api_checkout, name="api_checkout"),
    path("api/hold/", views.api_hold, name="api_hold"),

    path("held/", views.hold_list, name="hold_list"),
    path("held/<int:pk>/resume/", views.hold_resume, name="hold_resume"),
    path("held/<int:pk>/discard/", views.hold_discard, name="hold_discard"),

    path("payment-proofs/", views.payment_proof_list, name="payment_proof_list"),
    path(
        "payment-proofs/<int:pk>/image/",
        views.payment_proof_image,
        name="payment_proof_image",
    ),
    path(
        "payment-proofs/<int:pk>/approve/",
        views.payment_proof_approve,
        name="payment_proof_approve",
    ),
    path(
        "payment-proofs/<int:pk>/reject/",
        views.payment_proof_reject,
        name="payment_proof_reject",
    ),
    path(
        "payment-proofs/<int:pk>/",
        views.payment_proof_detail,
        name="payment_proof_detail",
    ),

    path("", views.sale_list, name="sale_list"),
    path("<int:pk>/", views.sale_detail, name="sale_detail"),
    path("<int:pk>/receipt/", views.receipt, name="receipt"),

    path("returns/", views.return_list, name="return_list"),
    path("returns/start/", views.return_start, name="return_start"),
    path("returns/<int:pk>/", views.return_detail, name="return_detail"),
    path("<int:pk>/return/", views.return_create, name="return_create"),
]
