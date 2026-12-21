# AESBizNiz ERP • Module and permission register

[Source snapshot](https://github.com/aestaines/store_management/tree/8b178eb9c592614d6eedccb849090bd7dbdafc5c) · 21 December 2026

Use the existing page for every authorized user. View includes search, filters, sort and pagination. Update covers opening Edit and saving. Grant detail, import, export, sensitive fields and workflow decisions independently. The following actions are design proposals. The route inventory below identifies actual endpoints. A route alone does not prove enforcement.

## Rollout order

Start with Catalog → Products → View. Retain the selected authorized branch and show its active warehouse stock only. A cashier and owner use the same list template. Keep the current branch-only product scope for personnel. Hide cost in HTML, sorting, APIs and downloads unless separately granted. Do not link to detail without permission. Test an allowed branch, another branch, another tenant, revoked assignment and expired subscription. Direct requests must enforce each action even when controls are hidden.

Next enable one action at a time on that page. Verify detail, export, update, create, import, archive, restore and cleanup independently. Import must enforce create/update, price and cost restrictions per row. A cleanup preview cannot authorize execution. Confirm the shared page works before redirecting old bookmarks. Repeat per resource. Owner onboarding still needs branch resolution without an employee record. Keep POS duty and terminal requirements independent.

## Functional areas and proposed grants

| Area | Resources and separately assignable actions | Scope or rule |
|---|---|---|
| 01 Catalog | Products • view, detail, create, update, archive, restore, import, export, cleanup preview, execute eligible deletion. Costs • view, change. Prices • change. Variants • create, edit, toggle. Barcodes • add, remove, print. Categories and subcategories • view, add, edit, toggle, delete. Brands and units • view, add, edit, delete. Conversions • add, remove. | Restrict shared reference changes separately from tenant products. |
| 02 Inventory | Stock and movements • view. Adjustments • enter, approve. Transfers • view, create, dispatch, receive. Counts • start, enter, reconcile. Expiry • view, export. Valuation • view. | Validate both locations and prevent unauthorized cross-branch totals. |
| 03 Point of sale | Open, select and lock terminal, scan, preview, apply discounts, request override, hold, resume, discard, upload proof, take split payments, complete checkout, print. | Duty location, own holds, terminal lock and store rules apply. |
| 04 Sales | Transactions • view, detail, reprint. Returns • view, create. Proofs • inspect image, approve, reject. Invoice series • view, create, edit, activate, suspend, close, replace. | Preserve finalized history. Separate proof submission and review. |
| 05 Purchasing | Orders • view, detail, create, edit draft, submit, approve, return to draft, cancel, print, receive. Receipts • view, detail. Payments • record. Returns • view, create. | Require correct order state and authorized receiving location. |
| 06 Suppliers | View, detail, create, update, activate, deactivate, link or unlink products, view terms, import, export. | Branch order lookup alone grants no directory management. |
| 07 Customers | Search, view, detail, add, edit, change status, view contact details, view history, import, export. | Limit checkout lookup to required fields. |
| 08 Promotions | View, detail, create, edit coverage, activate, deactivate, delete, view report, export CSV/XLSX/PDF. | Validate branch eligibility, conflicts and usage. |
| 09 Expenses | View, create, edit own, edit others, delete eligible entries, open receipt, submit, approve, reject. Categories • view, create, edit. | Protect receipts and finalized amounts. |
| 10 Reports | Discover, run, print and export per report. Separate cost, profit and consolidation grants. | Recheck slug and filters on download. |
| 11 Dashboard | Open, view individual sales, stock, finance and staff widgets, drill down. | Filter totals and links by underlying grants. |
| 12 Audit logs | Browse, inspect changes, view sensitive fields, export. | Read-only history within authorized scope. |
| 13 Accounts | Personnel • view, add, update, invite, cancel, activate, reopen, deactivate, assign branches, grant exceptions, bulk invite, import, view history, download rejects. Self • profile, photo, theme, password, sessions. | Separate self-service and administrative changes. |
| 14 Organization | Unit types, units and positions • view, create, edit, toggle. Assign staff, bulk assign, set supervisor, configure position actions. | Prevent self-escalation and disabling active dependencies. |
| 15 Business and branches | Register, edit, verify, appoint owner, delegate administrators, choose workspace, configure branches, warehouses, terminals and approvals, inspect evidence. | Separate platform verification from operations. Validate ownership and active membership. |
| 16 Communication | Mail • read, draft, send, reply, forward, delete. Chat • send, react, attach, download, manage groups. Notices • read, mark unread, broadcast. | Check participants and recipients for every file. |
| 17 Subscriptions and billing | Plans • create, edit, publish, retire, delete unused. Subscriptions • assign, change. Statements • issue, view, upload proof, verify payment. | Separate tenant billing access from platform decisions. |
| 18 Platform | Refresh registry, configure modules, arrange menu, manage application directory, process registration requests and maintain help. | Platform setup grants no private operational access. |

## Navigation and authorization

Group existing authorized links by section. Search only these links and their group names. Ctrl/Cmd+K focuses the menu. Enter opens the first match and Escape resets the filter. Keep branch query parameters. Action names belong on the resource page. Menu filtering never confers authority.

Existing position codes below come from [position_actions.py](../../apps/accounts/position_actions.py). Keep them stable. A shared module contract does not make two actions interchangeable. Check active account, tenant membership, subscription, branch, action, field and record state on each request. Explicit denials win. Unknown actions default to denied.

| Existing code | Label | Module contract | Requires |
|---|---|---|---|
| `view_dashboard` | Dashboard | `aes.platform.dashboard.view` | — |
| `use_pos` | POS checkout | `aes.retail.pos.open` | — |
| `apply_discounts` | Manual discounts | `aes.retail.pos.discount` | use_pos |
| `hold_sale` | Hold a walk-in sale | `aes.retail.pos.hold` | use_pos |
| `resume_sale` | Resume own held sales | `aes.retail.pos.resume` | use_pos |
| `view_products` | View products | `aes.retail.catalog.view` | — |
| `view_cost_price` | View unit costs | `aes.retail.catalog.view_cost` | view_products |
| `view_inventory` | View stock | `aes.retail.inventory.view` | — |
| `adjust_stock` | Adjust stock | `aes.retail.inventory.adjust` | view_inventory |
| `transfer_stock` | Transfer within branch | `aes.retail.inventory.transfer` | view_inventory |
| `start_count` | Start a physical count | `aes.retail.inventory.count` | view_inventory |
| `view_sales` | View sales | `aes.retail.sales.view` | — |
| `view_promotions` | View branch promotions | `aes.retail.promotions.view` | — |
| `view_suppliers` | View suppliers on branch orders | `aes.retail.suppliers.manage` | — |
| `view_purchases` | View purchase orders | `aes.retail.purchases.manage` | — |
| `submit_purchase` | Submit draft orders | `aes.retail.purchases.manage` | view_purchases |
| `approve_purchases` | Approve pending orders | `aes.retail.purchases.approve` | view_purchases |
| `view_customers` | View customer names on branch sales | `aes.retail.customers.manage` | — |
| `view_expenses` | View expenses | `aes.retail.expenses.manage` | — |
| `create_expense` | Add expenses | `aes.retail.expenses.manage` | view_expenses |
| `edit_own_expense` | Edit own expenses | `aes.retail.expenses.manage` | view_expenses |
| `view_reports` | View daily sales totals | `aes.retail.reports.view` | — |
| `export_sales_summary` | Export daily totals to CSV | `aes.retail.reports.export` | view_reports |

## Future modules • planning only

| Module | Candidate actions |
|---|---|
| HRIS | View profile, edit employment, inspect documents, manage benefits |
| Timekeeping | Clock in/out, manage shifts, correct punches, approve overtime |
| Leave | Request, withdraw, approve, reject, adjust balances |
| Payroll | Compute, review, approve, release, read own payslip |
| Accounting | Maintain accounts, prepare journal, post, reverse, close period |
| Delivery | Assign driver, dispatch, track, record delivery proof |
| Online ordering | Submit, confirm, take payment, fulfill, cancel, refund |
| Loyalty | Enroll, award points, redeem, adjust |
| Assets | Register, assign, maintain, depreciate, dispose |
| CRM | Manage leads, assign opportunities, record interactions, export |
| Documents | Upload, read, download, version, approve, archive |
| Workflows | Define steps, delegate, approve, reject, escalate |

## Route inventory by Django app

The 18 areas share 15 apps. POS and Sales share sales. Communication, subscriptions and platform administration share core. Routes are relative to the app prefix. Keep existing personnel routes during migration.

### [core](../../apps/core/urls.py)

| Route name | Relative URL |
|---|---|
| `core:modules` | `modules/` |
| `core:module_refresh` | `modules/refresh/` |
| `core:module_configure` | `modules/<str:key>/configure/` |
| `core:chat_file` | `chat/files/<int:pk>/` |
| `core:communications` | `messages/` |
| `core:messages` | `messages/<int:business_id>/<slug:folder>/` |
| `core:applications` | `subscriptions/applications/` |
| `core:application_new` | `subscriptions/applications/new/` |
| `core:application_edit` | `subscriptions/applications/<int:pk>/` |
| `core:notice_read` | `notifications/<int:pk>/read/` |
| `core:notice_unread` | `notifications/<int:pk>/unread/` |
| `core:notifications` | `notifications/` |
| `core:open_notice` | `notifications/<int:pk>/` |
| `core:visibility` | `subscriptions/plans/<int:pk>/visibility/` |
| `core:requests` | `subscriptions/requests/` |
| `core:update_request` | `subscriptions/requests/<int:pk>/` |
| `core:my_subscription` | `my-subscription/` |
| `core:subscription_billing` | `subscriptions/billing/` |
| `core:subscription_issue` | `subscriptions/<int:pk>/issue/` |
| `core:statement` | `statements/<int:pk>/` |
| `core:payment_attachment` | `subscriptions/attachments/<int:pk>/` |
| `core:statement_proof` | `statement-proofs/<int:pk>/` |
| `core:subscriptions` | `subscriptions/` |
| `core:subscription_setup` | `subscriptions/setup/` |
| `core:subscription_plans` | `subscriptions/plans/` |
| `core:subscription_presentation` | `subscriptions/plans/<int:pk>/presentation/` |
| `core:subscription_edit` | `subscriptions/plans/<int:pk>/edit/` |
| `core:subscription_delete` | `subscriptions/plans/<int:pk>/delete/` |
| `core:subscription_publish` | `subscriptions/plans/new/` |
| `core:subscription_manage` | `subscriptions/<int:pk>/` |
| `core:help_center` | `help/` |

### [accounts](../../apps/accounts/urls.py)

| Route name | Relative URL |
|---|---|
| `accounts:staff_order` | `my-permissions/purchases/<int:pk>/` |
| `accounts:staff_stock` | `my-permissions/inventory/<slug:operation>/` |
| `accounts:staff_expense` | `my-permissions/expenses/add/` |
| `accounts:staff_expense_edit` | `my-permissions/expenses/<int:pk>/edit/` |
| `accounts:my_permissions` | `my-permissions/` |
| `accounts:branch_records` | `my-permissions/<slug:module>/` |
| `accounts:personnel_bulk_invitations` | `personnel/bulk-invitations/` |
| `accounts:personnel_import` | `personnel/import/` |
| `accounts:personnel_import_template` | `personnel/import/template/` |
| `accounts:personnel_import_history` | `personnel/import/history/` |
| `accounts:personnel_import_rejected` | `personnel/import/history/<int:pk>/rejected/` |
| `accounts:appearance` | `profile/appearance/` |
| `accounts:personnel_permissions` | `personnel/<int:pk>/permissions/` |
| `accounts:personnel_lifecycle` | `personnel/<int:pk>/lifecycle/` |
| `accounts:personnel_invitation` | `personnel/<int:pk>/invitation/` |
| `accounts:accept_assisted` | `accept-assisted/` |
| `accounts:accept_personnel` | `accept-personnel/` |
| `accounts:invite_administrator` | `business-users/<int:pk>/invite/` |
| `accounts:cancel_administrator_invitation` | `business-users/<int:pk>/invitations/<int:invite_pk>/cancel/` |
| `accounts:accept_administrator` | `accept-administrator/` |
| `accounts:login` | `login/` |
| `accounts:logout` | `logout/` |
| `accounts:profile_photo_update` | `profile/photo/update/` |
| `accounts:profile_photo` | `profile/photo/` |
| `accounts:profile` | `profile/` |
| `accounts:password_change` | `password/change/` |
| `accounts:password_reset` | `password/reset/` |
| `accounts:password_reset_done` | `password/reset/sent/` |
| `accounts:password_reset_confirm` | `reset/<uidb64>/<token>/` |
| `accounts:password_reset_complete` | `reset/done/` |
| `accounts:sessions` | `sessions/` |
| `accounts:session_revoke_others` | `sessions/revoke-others/` |
| `accounts:session_revoke` | `sessions/<str:key>/revoke/` |
| `accounts:personnel_create` | `personnel/new/` |
| `accounts:personnel_photo` | `personnel/<int:pk>/photo/` |
| `accounts:personnel_branches` | `personnel/<int:pk>/branches/` |
| `accounts:personnel_edit` | `personnel/<int:pk>/edit/` |
| `accounts:personnel_list` | `personnel/` |
| `accounts:business_user_list` | `business-users/` |
| `accounts:user_list` | `users/` |
| `accounts:user_create` | `users/new/` |
| `accounts:user_edit` | `users/<int:pk>/edit/` |
| `accounts:user_toggle` | `users/<int:pk>/toggle/` |
| `accounts:role_list` | `roles/` |
| `accounts:role_edit` | `roles/<int:pk>/edit/` |
| `accounts:login_history` | `login-history/` |

### [stores](../../apps/stores/urls.py)

| Route name | Relative URL |
|---|---|
| `stores:workspace_search` | `workspace/search/` |
| `stores:workspace_switch` | `workspace/` |
| `stores:business_options` | `business-options/` |
| `stores:owner_user_options` | `business-entities/<int:pk>/owner-user-options/` |
| `stores:administrator_user_options` | `business-entities/<int:pk>/administrators/user-options/` |
| `stores:business_administrator_permissions` | `business-entities/<int:pk>/administrators/<int:membership_pk>/permissions/` |
| `stores:business_administrator_add` | `business-entities/<int:pk>/administrators/add/` |
| `stores:business_administrator_remove` | `business-entities/<int:pk>/administrators/<int:membership_pk>/remove/` |
| `stores:business_administrator_index` | `business-administrators/` |
| `stores:settings` | `settings/` |
| `stores:registration_document_view` | `registration-documents/<int:pk>/view/` |
| `stores:api_regulatory_approval_terminal_options` | `api/regulatory-approvals/terminals/` |
| `stores:regulatory_approval_list` | `regulatory-approvals/` |
| `stores:regulatory_approval_create` | `regulatory-approvals/new/` |
| `stores:regulatory_approval_edit` | `regulatory-approvals/<int:pk>/edit/` |
| `stores:regulatory_approval_action` | `regulatory-approvals/<int:pk>/action/<str:action>/` |
| `stores:business_entity_assign_owner` | `business-entities/<int:pk>/assign-owner/` |
| `stores:business_administrators` | `business-entities/<int:pk>/administrators/` |
| `stores:business_entity_create` | `business-entities/new/` |
| `stores:business_entity_edit` | `business-entities/<int:pk>/edit/` |
| `stores:business_entity_verify` | `business-entities/<int:pk>/verify/` |
| `stores:store_create` | `new/` |
| `stores:store_edit` | `<int:pk>/edit/` |
| `stores:store_verify` | `<int:pk>/verify-registration/` |
| `stores:pos_terminal_create` | `terminals/new/` |
| `stores:pos_terminal_edit` | `terminals/<int:pk>/edit/` |
| `stores:warehouse_create` | `warehouses/new/` |
| `stores:warehouse_edit` | `warehouses/<int:pk>/edit/` |
| `stores:warehouse_toggle` | `warehouses/<int:pk>/toggle/` |

### [organization](../../apps/organization/urls.py)

| Route name | Relative URL |
|---|---|
| `organization:position_roles` | `<int:business_id>/positions/<int:position_id>/roles/` |
| `organization:bulk_position` | `<int:business_id>/positions/<int:position_id>/assign/` |
| `organization:position_personnel` | `<int:business_id>/positions/<int:position_id>/personnel/` |
| `organization:supervisor_options` | `<int:business_id>/personnel/<int:membership_id>/supervisor-options/` |
| `organization:reporting` | `<int:business_id>/personnel/<int:membership_id>/reporting/` |
| `organization:personnel` | `<int:business_id>/personnel/` |
| `organization:appointment` | `<int:business_id>/personnel/<int:membership_id>/` |
| `organization:metadata_create` | `<int:business_id>/<str:tab>/new/` |
| `organization:metadata_edit` | `<int:business_id>/<str:tab>/<int:object_id>/edit/` |
| `organization:metadata_status` | `<int:business_id>/<str:tab>/<int:object_id>/status/` |
| `organization:index` | `./` |
| `organization:overview` | `<int:business_id>/` |

### [dashboard](../../apps/dashboard/urls.py)

| Route name | Relative URL |
|---|---|
| `dashboard:index` | `./` |

### [catalog](../../apps/catalog/urls.py)

| Route name | Relative URL |
|---|---|
| `catalog:category_list` | `categories/` |
| `catalog:category_create` | `categories/new/` |
| `catalog:category_edit` | `categories/<int:pk>/edit/` |
| `catalog:category_toggle` | `categories/<int:pk>/toggle/` |
| `catalog:category_delete` | `categories/<int:pk>/delete/` |
| `catalog:subcategory_list` | `subcategories/` |
| `catalog:subcategory_create` | `subcategories/new/` |
| `catalog:subcategory_edit` | `subcategories/<int:pk>/edit/` |
| `catalog:subcategory_toggle` | `subcategories/<int:pk>/toggle/` |
| `catalog:subcategory_delete` | `subcategories/<int:pk>/delete/` |
| `catalog:brand_list` | `brands/` |
| `catalog:brand_create` | `brands/new/` |
| `catalog:brand_edit` | `brands/<int:pk>/edit/` |
| `catalog:brand_delete` | `brands/<int:pk>/delete/` |
| `catalog:unit_list` | `units/` |
| `catalog:unit_create` | `units/new/` |
| `catalog:unit_edit` | `units/<int:pk>/edit/` |
| `catalog:unit_delete` | `units/<int:pk>/delete/` |
| `catalog:conversion_create` | `conversions/new/` |
| `catalog:conversion_delete` | `conversions/<int:pk>/delete/` |
| `catalog:product_list` | `products/` |
| `catalog:product_bulk_status` | `products/bulk-status/` |
| `catalog:product_create` | `products/new/` |
| `catalog:product_import` | `products/import/` |
| `catalog:product_import_template` | `products/import/template/` |
| `catalog:product_export_pdf` | `products/export/pdf/` |
| `catalog:product_export` | `products/export/` |
| `catalog:product_cleanup` | `products/cleanup/` |
| `catalog:product_cleanup_confirm` | `products/cleanup/confirm/` |
| `catalog:product_cleanup_execute` | `products/cleanup/execute/` |
| `catalog:product_detail` | `products/<int:pk>/` |
| `catalog:product_edit` | `products/<int:pk>/edit/` |
| `catalog:product_toggle` | `products/<int:pk>/toggle/` |
| `catalog:product_conversion_create` | `products/<int:pk>/conversions/new/` |
| `catalog:variant_create` | `products/<int:pk>/variants/new/` |
| `catalog:variant_edit` | `variants/<int:pk>/edit/` |
| `catalog:variant_toggle` | `variants/<int:pk>/toggle/` |
| `catalog:barcode_create` | `variants/<int:pk>/barcodes/new/` |
| `catalog:barcode_delete` | `barcodes/<int:pk>/delete/` |
| `catalog:variant_label` | `variants/<int:pk>/label/` |
| `catalog:api_variant_search` | `api/variants/search/` |
| `catalog:api_category_subcategories` | `api/categories/<int:category_id>/subcategories/` |

### [inventory](../../apps/inventory/urls.py)

| Route name | Relative URL |
|---|---|
| `inventory:overview` | `./` |
| `inventory:movement_list` | `movements/` |
| `inventory:adjust` | `adjust/` |
| `inventory:transfer_list` | `transfers/` |
| `inventory:transfer_create` | `transfers/new/` |
| `inventory:transfer_detail` | `transfers/<int:pk>/` |
| `inventory:count_list` | `counts/` |
| `inventory:count_create` | `counts/new/` |
| `inventory:count_detail` | `counts/<int:pk>/` |
| `inventory:expiry` | `expiry/` |
| `inventory:expiry_export` | `expiry/export/` |

### [purchases](../../apps/purchases/urls.py)

| Route name | Relative URL |
|---|---|
| `purchases:order_list` | `orders/` |
| `purchases:order_create` | `orders/new/` |
| `purchases:order_detail` | `orders/<int:pk>/` |
| `purchases:order_edit` | `orders/<int:pk>/edit/` |
| `purchases:order_print` | `orders/<int:pk>/print/` |
| `purchases:order_submit` | `orders/<int:pk>/submit/` |
| `purchases:order_approve` | `orders/<int:pk>/approve/` |
| `purchases:order_draft` | `orders/<int:pk>/draft/` |
| `purchases:order_cancel` | `orders/<int:pk>/cancel/` |
| `purchases:order_receive` | `orders/<int:pk>/receive/` |
| `purchases:receipt_list` | `receipts/` |
| `purchases:receipt_detail` | `receipts/<int:pk>/` |
| `purchases:payment_create` | `payments/new/` |
| `purchases:return_list` | `returns/` |
| `purchases:return_create` | `returns/new/` |
| `purchases:return_detail` | `returns/<int:pk>/` |

### [suppliers](../../apps/suppliers/urls.py)

| Route name | Relative URL |
|---|---|
| `suppliers:supplier_list` | `./` |
| `suppliers:supplier_create` | `new/` |
| `suppliers:supplier_detail` | `<int:pk>/` |
| `suppliers:supplier_edit` | `<int:pk>/edit/` |
| `suppliers:supplier_toggle` | `<int:pk>/toggle/` |
| `suppliers:supplier_product_add` | `<int:pk>/products/new/` |
| `suppliers:supplier_product_delete` | `products/<int:pk>/delete/` |

### [sales](../../apps/sales/urls.py)

| Route name | Relative URL |
|---|---|
| `sales:pos` | `pos/` |
| `sales:api_invoice_series_terminal_options` | `api/invoice-series/terminals/` |
| `sales:invoice_series_list` | `invoice-series/` |
| `sales:invoice_series_create` | `invoice-series/new/` |
| `sales:invoice_series_detail` | `invoice-series/<int:pk>/` |
| `sales:invoice_series_edit` | `invoice-series/<int:pk>/edit/` |
| `sales:invoice_series_action` | `invoice-series/<int:pk>/action/<str:action>/` |
| `sales:invoice_series_replacement` | `invoice-series/<int:pk>/replacement/` |
| `sales:api_terminal_options` | `api/terminals/` |
| `sales:api_terminal_acquire` | `api/terminals/acquire/` |
| `sales:api_terminal_heartbeat` | `api/terminals/heartbeat/` |
| `sales:api_terminal_release` | `api/terminals/release/` |
| `sales:api_lookup` | `api/lookup/` |
| `sales:api_search` | `api/search/` |
| `sales:api_preview` | `api/preview/` |
| `sales:api_payment_proof_upload` | `api/payment-proof/upload/` |
| `sales:api_checkout` | `api/checkout/` |
| `sales:api_hold` | `api/hold/` |
| `sales:hold_list` | `held/` |
| `sales:hold_resume` | `held/<int:pk>/resume/` |
| `sales:hold_discard` | `held/<int:pk>/discard/` |
| `sales:payment_proof_list` | `payment-proofs/` |
| `sales:payment_proof_image` | `payment-proofs/<int:pk>/image/` |
| `sales:payment_proof_approve` | `payment-proofs/<int:pk>/approve/` |
| `sales:payment_proof_reject` | `payment-proofs/<int:pk>/reject/` |
| `sales:payment_proof_detail` | `payment-proofs/<int:pk>/` |
| `sales:sale_list` | `./` |
| `sales:sale_detail` | `<int:pk>/` |
| `sales:receipt` | `<int:pk>/receipt/` |
| `sales:return_list` | `returns/` |
| `sales:return_start` | `returns/start/` |
| `sales:return_detail` | `returns/<int:pk>/` |
| `sales:return_create` | `<int:pk>/return/` |

### [customers](../../apps/customers/urls.py)

| Route name | Relative URL |
|---|---|
| `customers:customer_list` | `./` |
| `customers:customer_create` | `new/` |
| `customers:customer_detail` | `<int:pk>/` |
| `customers:customer_edit` | `<int:pk>/edit/` |
| `customers:customer_toggle` | `<int:pk>/toggle/` |
| `customers:api_search` | `api/search/` |

### [expenses](../../apps/expenses/urls.py)

| Route name | Relative URL |
|---|---|
| `expenses:expense_list` | `./` |
| `expenses:expense_create` | `new/` |
| `expenses:expense_edit` | `<int:pk>/edit/` |
| `expenses:expense_delete` | `<int:pk>/delete/` |
| `expenses:expense_receipt` | `<int:pk>/receipt/` |
| `expenses:category_list` | `categories/` |
| `expenses:category_create` | `categories/new/` |
| `expenses:category_edit` | `categories/<int:pk>/edit/` |

### [promotions](../../apps/promotions/urls.py)

| Route name | Relative URL |
|---|---|
| `promotions:list` | `./` |
| `promotions:report` | `report/` |
| `promotions:report_csv` | `report/export/csv/` |
| `promotions:report_excel` | `report/export/excel/` |
| `promotions:report_pdf` | `report/export/pdf/` |
| `promotions:create` | `new/` |
| `promotions:detail` | `<int:pk>/` |
| `promotions:edit` | `<int:pk>/edit/` |
| `promotions:delete` | `<int:pk>/delete/` |
| `promotions:toggle_status` | `<int:pk>/toggle-status/` |

### [reports](../../apps/reports/urls.py)

| Route name | Relative URL |
|---|---|
| `reports:index` | `./` |
| `reports:report` | `<slug:slug>/` |

### [audit_logs](../../apps/audit_logs/urls.py)

| Route name | Relative URL |
|---|---|
| `audit_logs:list` | `./` |
| `audit_logs:detail` | `<int:pk>/` |
