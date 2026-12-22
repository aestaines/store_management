# Page route inventory — first batch

Source: dashboard/urls.py, catalog/urls.py, catalog/views.py and core/navigation.py.
Inventory only; no access changes.

| Page key | Explicit route names (namespace omitted) |
|---|---|
| dashboard.home | dashboard:index |
| catalog.products | product_list, product_bulk_status, product_create, product_import, product_import_template, product_export_pdf, product_export, product_detail, product_edit, product_toggle, product_conversion_create, variant_create, variant_edit, variant_toggle, barcode_create, barcode_delete, variant_label |
| settings.catalog.categories | category_list, category_create, category_edit, category_toggle, category_delete |
| settings.catalog.subcategories | subcategory_list, subcategory_create, subcategory_edit, subcategory_toggle, subcategory_delete |
| settings.catalog.brands | brand_list, brand_create, brand_edit, brand_delete |
| settings.catalog.units | unit_list, unit_create, unit_edit, unit_delete |
| settings.catalog.conversions | conversion_create |
| catalog.product_cleanup | product_cleanup, product_cleanup_confirm, product_cleanup_execute |

Unresolved shared routes: conversion_delete (product-specific versus general),
api_variant_search (shared purchasing/inventory lookup), api_category_subcategories
(product form and reference lookup). Require explicit caller-independent scope
and read-only projection or separate routes before enabling. Product cleanup
is a separate bulk destructive workflow; review with owner before activation.

Current catalog decorators distinguish VIEW and MANAGE; product lookup also
uses access_any. Do not replace these until all handlers, form choices,
reference ownership, export and import scope have been audited. Catalog
reference tenant isolation is unfinished on a separate branch. Dashboard is
the proposed first pilot, after its query scope and links are verified.

## Retail operations route inventory

Namespace is the first column. These are candidate mappings, not live grants.

| Namespace | Page | Routes |
|---|---|---|
| sales | pos.checkout | pos, api_terminal_options, api_terminal_acquire, api_terminal_heartbeat, api_terminal_release, api_lookup, api_search, api_preview, api_payment_proof_upload, api_checkout, api_hold |
| sales | sales.held | hold_list, hold_resume, hold_discard |
| sales | sales.transactions | sale_list, sale_detail |
| sales | sales.returns | return_list, return_start, return_detail, return_create |
| sales | sales.payment_verification | payment_proof_list, payment_proof_image, payment_proof_approve, payment_proof_reject, payment_proof_detail |
| sales | settings.invoice_series | api_invoice_series_terminal_options, invoice_series_list, invoice_series_create, invoice_series_detail, invoice_series_edit, invoice_series_action, invoice_series_replacement |
| inventory | inventory.overview | overview |
| inventory | inventory.movements | movement_list |
| inventory | inventory.adjustments | adjust |
| inventory | inventory.transfers | transfer_list, transfer_create, transfer_detail |
| inventory | inventory.counts | count_list, count_create, count_detail |
| inventory | inventory.expiry | expiry, expiry_export |
| purchases | purchases.orders | order_list, order_create, order_detail, order_edit, order_print, order_submit, order_draft, order_cancel |
| purchases | purchases.approvals | order_approve |
| purchases | purchases.receiving | order_receive, receipt_list, receipt_detail |
| purchases | purchases.payments | payment_create |
| purchases | purchases.returns | return_list, return_create, return_detail |

Shared sales receipt route needs explicit sale ownership and branch scope for
POS and transaction users. Held-sale resume must also validate terminal and
checkout eligibility. Approval and payment workflows require independent entry
pages or protected links. Inspect POST dispatch in transfer/count/detail and
order state transitions before activation. Preserve payment proof privacy,
invoice lifecycle rules, stock constraints, audit and transaction boundaries.

## Business support routes

| Namespace | Page | Routes |
|---|---|---|
| suppliers | purchasing.suppliers | supplier_list, supplier_create, supplier_detail, supplier_edit, supplier_toggle, supplier_product_add, supplier_product_delete |
| customers | business.customers | customer_list, customer_create, customer_detail, customer_edit, customer_toggle |
| promotions | business.promotions | list, create, detail, edit, delete, toggle_status |
| promotions | reports.promotions | report, report_csv, report_excel, report_pdf |
| expenses | business.expenses | expense_list, expense_create, expense_edit, expense_delete, expense_receipt |
| expenses | settings.expense_categories | category_list, category_create, category_edit |
| reports | reports.index | index |

Shared customers:api_search requires scoped lookup for POS and customer pages.
reports:report dispatches by slug: inventory report identifiers and enforce
per-report page access before rendering or export. Do not authorize all report
slugs from a single route name. Expense receipts require private record access;
supplier-product links and promotion products require tenant ownership checks.
