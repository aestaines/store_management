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

## Administration and collaboration

Candidate route families, not active grants. Namespace prefixes are explicit.

| Namespace | Boundary | Routes |
|---|---|---|
| organization | organization.structure | index, overview, metadata_create, metadata_edit, metadata_status |
| organization | organization.appointments | bulk_position, position_personnel, supervisor_options, reporting, personnel, appointment |
| organization | organization.page_access (owner-controlled) | position_capabilities, position_roles (consolidate) |
| accounts | administration.personnel | personnel_create, personnel_photo, personnel_branches, personnel_edit, personnel_list, personnel_lifecycle, personnel_invitation, personnel_bulk_invitations, personnel_import, personnel_import_template, personnel_import_history, personnel_import_rejected |
| accounts | administration.personnel_access (owner-controlled) | personnel_permissions |
| accounts | administration.business_users | business_user_list, invite_administrator, cancel_administrator_invitation |
| accounts | platform.users | user_list, user_create, user_edit, user_toggle |
| accounts | platform.roles | role_list, role_edit |
| accounts | platform.login_history | login_history |
| stores | administration.administrators | administrator_user_options, business_administrator_add, business_administrator_remove, business_administrator_purge, business_administrator_index, business_administrators |
| stores | administration.administrator_access (owner-controlled) | business_administrator_permissions |
| stores | settings.branches | store_create, store_edit |
| stores | settings.warehouses | warehouse_create, warehouse_edit, warehouse_toggle |
| stores | settings.terminals | pos_terminal_create, pos_terminal_edit |
| stores | settings.printers | printer_create, printer_edit |
| stores | settings.regulatory | api_regulatory_approval_terminal_options, regulatory_approval_list, regulatory_approval_create, regulatory_approval_edit, regulatory_approval_action |
| stores | platform.business_registration | owner_user_options, business_entity_assign_owner, business_entity_create, business_entity_verify, store_verify |
| core | platform.modules | modules, module_refresh, module_configure |
| core | platform.subscription_applications | applications, application_new, application_edit, requests, update_request |
| core | platform.subscription_plans | visibility, subscription_plans, subscription_presentation, subscription_edit, subscription_delete, subscription_publish |
| core | platform.subscriptions | subscriptions, subscription_setup, subscription_manage |
| core | platform.billing | subscription_billing, subscription_issue |
| core | owner.subscription | my_subscription |
| core | business.collaboration | communications, messages, chat_file |
| audit_logs | administration.audit | list, detail |

Special routes requiring independent policy rather than ordinary page grants:
- accounts login/logout, password reset/change, acceptance, profile/photo,
  appearance, sessions and session revocation: public token flows or self-service.
- accounts my_permissions: self-service read-only; branch_records, staff_order,
  staff_stock, staff_expense and staff_expense_edit are transitional operational
  handlers with dynamic module/operation dispatch; migrate to canonical pages.
- stores workspace_search/workspace_switch/business_options: scoped workspace
  utilities; settings is a shared landing page; business_entity_edit and
  registration_document_view require explicit owner/platform scope review.
- core notice_read/notice_unread/notifications/open_notice: recipient scope.
  statement/payment_attachment/statement_proof: shared owner/platform billing
  with object scope. help_center: baseline authenticated help.
- organization metadata routes dispatch by tab: validate exact tab and
  distinguish permission administration from ordinary structure edits.
- collaboration folders and attachments require participant/tenant checks.
- No page grant may enable self-escalation, owner transfer, platform privileges
  or modification of another tenant. Existing owner-only controls remain.

Next: inspect root URL configuration and dynamic dispatch; implement a static
validated registry in shadow mode, without changing production authorization.
