# Store Management System — Enhancement Backlog

> Working roadmap for UX, functionality, quality, and commercial readiness.
> Update status only after implementation and verification. Keep detailed implementation notes and test results.

## Status definitions
- [ ] Planned
- [ ] In Progress
- [x] Completed
- [ ] Deferred
- [ ] Needs Review

## Working agreement
1. Inspect current code before changing it.
2. Preserve existing business rules, permissions, and store/branch scoping.
3. Use dedicated templates for specialized workflows; share stable components rather than forcing every page into one generic template.
4. Keep filtering, sorting, pagination, validation, and authorization server-side. JavaScript improves interaction only.
5. Implement one logical improvement at a time; test it before marking complete.
6. Verify desktop and mobile behavior and check related modules for regressions.
7. Record test results and commit references in the relevant item.

## Backlog

| ID | Module / Area | Category | Enhancement | Priority | Status | Notes / Evidence |
|---|---|---|---|---|---|---|
| ENH-001 | Global UI/UX | Search & Filtering | Searchable dropdown filters | High | Planned |  |
| ENH-002 | Global UI/UX | Search & Filtering | Searchable multi-select filters where appropriate | High | Planned |  |
| ENH-003 | Global UI/UX | Search & Filtering | Select All and Clear actions in multi-select filters | High | Planned |  |
| ENH-004 | Global UI/UX | Search & Filtering | Search within multi-select options | High | Planned |  |
| ENH-005 | Global UI/UX | Search & Filtering | Show selected-item count | High | Planned |  |
| ENH-006 | Global UI/UX | Search & Filtering | Show selected filters as removable chips/tags | High | Planned |  |
| ENH-007 | Global UI/UX | Search & Filtering | Clear All Filters action | High | Planned |  |
| ENH-008 | Global UI/UX | Search & Filtering | Dependent filters (for example Category → Subcategory) | High | Planned |  |
| ENH-009 | Global UI/UX | Search & Filtering | Combine filters correctly using AND/OR rules as intended | High | Planned |  |
| ENH-010 | Global UI/UX | Search & Filtering | Preserve filters across pagination | High | Planned |  |
| ENH-011 | Global UI/UX | Search & Filtering | Preserve filters when sorting | High | Planned |  |
| ENH-012 | Global UI/UX | Search & Filtering | Useful empty state when no records match | High | Planned |  |
| ENH-013 | Global UI/UX | Search & Filtering | Date-range filters where relevant | High | Planned |  |
| ENH-014 | Global UI/UX | Search & Filtering | Quick date presets: Today, This Week, This Month, Custom | High | Planned |  |
| ENH-015 | Global UI/UX | Tables | Sortable table headers with direction indicator | High | Planned |  |
| ENH-016 | Global UI/UX | Tables | Configurable visible columns where useful | High | Planned |  |
| ENH-017 | Global UI/UX | Tables | Consistent column alignment, spacing, and truncation | High | Planned |  |
| ENH-018 | Global UI/UX | Tables | Consistent status badges | High | Planned |  |
| ENH-019 | Global UI/UX | Tables | Responsive table behavior on mobile | High | Planned |  |
| ENH-020 | Global UI/UX | Tables | Sticky headers where useful | High | Planned |  |
| ENH-021 | Global UI/UX | Tables | Consistent pagination with page-size options, numbered navigation, first/last, record range, and responsive layout | High | Completed | Shared `partials/_pagination.html` enhanced with elided numbered pages, first/last and previous/next controls, active-page styling, record range, and page-size selector. User verified mobile layout and behavior. |
| ENH-022 | Global UI/UX | Tables | Bulk selection and bulk actions where safe | High | Planned |  |
| ENH-023 | Global UI/UX | Tables | Clear display of long text, currency, and quantities | High | Planned |  |
| ENH-024 | Global UI/UX | Toolbars & Actions | Consistent toolbar layout | High | Planned |  |
| ENH-025 | Global UI/UX | Toolbars & Actions | Consistent button colors, labels, and icons | High | Planned |  |
| ENH-026 | Global UI/UX | Toolbars & Actions | Clearly distinguish primary, secondary, and destructive actions | High | Planned |  |
| ENH-027 | Global UI/UX | Toolbars & Actions | Group related actions into dropdowns where useful | High | Planned |  |
| ENH-028 | Global UI/UX | Toolbars & Actions | Show actions according to user permissions | High | Planned |  |
| ENH-029 | Global UI/UX | Toolbars & Actions | Confirmation dialogs for destructive operations | High | Planned |  |
| ENH-030 | Global UI/UX | Toolbars & Actions | Loading indicators for long-running actions | High | Planned |  |
| ENH-031 | Global UI/UX | Toolbars & Actions | Prevent duplicate submissions | High | Planned |  |
| ENH-032 | Global UI/UX | Forms | Consistent form layout and field grouping | High | Planned |  |
| ENH-033 | Global UI/UX | Forms | Searchable dropdowns for large datasets | High | Planned |  |
| ENH-034 | Global UI/UX | Forms | Dependent dropdowns | High | Planned |  |
| ENH-035 | Global UI/UX | Forms | Multi-select controls where appropriate | High | Planned |  |
| ENH-036 | Global UI/UX | Forms | Clear labels, help text, and required-field indicators | High | Planned |  |
| ENH-037 | Global UI/UX | Forms | Inline validation and clear error messages | High | Planned |  |
| ENH-038 | Global UI/UX | Forms | Image/file previews where applicable | High | Planned |  |
| ENH-039 | Global UI/UX | Forms | Warn about unsaved changes when leaving a form | High | Planned |  |
| ENH-040 | Global UI/UX | Forms | Prevent accidental duplicate submissions | High | Planned |  |
| ENH-041 | Global UI/UX | Forms | Responsive mobile form layouts | High | Planned |  |
| ENH-042 | Global UI/UX | Consistency & Accessibility | Consistent typography, colors, spacing, and icons | High | Planned |  |
| ENH-043 | Global UI/UX | Consistency & Accessibility | Consistent page headings and breadcrumbs | High | Planned |  |
| ENH-044 | Global UI/UX | Consistency & Accessibility | Consistent success/error/warning notifications | High | Planned |  |
| ENH-045 | Global UI/UX | Consistency & Accessibility | Helpful empty states and loading states | High | Planned |  |
| ENH-046 | Global UI/UX | Consistency & Accessibility | Tooltips for unfamiliar controls | High | Planned |  |
| ENH-047 | Global UI/UX | Consistency & Accessibility | Keyboard-friendly navigation | High | Planned |  |
| ENH-048 | Global UI/UX | Consistency & Accessibility | Accessible labels, focus states, and contrast | High | Planned |  |
| ENH-049 | Global UI/UX | Consistency & Accessibility | Preserve navigation and scroll position where appropriate | High | Planned |  |
| ENH-050 | Global UI/UX | Consistency & Accessibility | Test key workflows on phone and tablet | High | Planned |  |
| ENH-051 | Catalog / Products | Product List | Dedicated Product List template, separate from generic list | High | Completed | Product List now uses `catalog/product_list.html`; `render_list()` supports an optional template name while other modules retain the generic default. |
| ENH-052 | Catalog / Products | Product List | Sortable product columns | High | Completed | Product List supports ascending/descending sorting for Product, Category, Brand, Price, Cost (only for users with cost-price permission), and Stock. Sort indicators are displayed; search and filters are preserved, and sorting resets pagination to page 1. User verified functionality and pushed changes. |
| ENH-053 | Catalog / Products | Product List | Searchable multi-select Category filter | High | Completed | Product List Category filter supports searchable multi-select, Select All/Clear, selected count, and dropdown-contained selections. Server-side filtering remains in Django. User tested successfully and pushed changes. |
| ENH-054 | Catalog / Products | Product List | Searchable multi-select Subcategory filter | High | Completed | Product List Subcategory filter supports searchable multi-select, Select All/Clear, selected count, and dropdown-contained selections. User tested successfully and pushed changes. |
| ENH-055 | Catalog / Products | Product List | Category → Subcategory dependent filtering | High | Completed | Subcategory options respond to selected categories; deselected categories hide and clear their subcategories, and clearing all categories clears subcategory selections while making all subcategories available. User tested successfully and pushed changes. |
| ENH-056 | Catalog / Products | Product List | Searchable multi-select Brand filter | High | Completed | Brand filter supports searchable multi-select, Select All/Clear, selected count, and dropdown-contained selections. Brand selections are preserved across pagination and sorting. User verified the UI behavior; `python manage.py check` passed and `python manage.py test apps.catalog` passed (64 tests). |
| ENH-057 | Catalog / Products | Product List | Stock availability filter | High | Completed | Existing server-side single-select filter supports In Stock, Low Stock, and Out of Stock. Clarified the default label to “All stock levels”; user pulled the change and verified with `python manage.py test apps.catalog` (64 tests passed). Code commit: `ecc2f48`. |
| ENH-058 | Catalog / Products | Product List | Active/Inactive filter | High | Completed | Existing server-side status filtering supports Active only (default), Inactive only, and All products. Clarified the inactive option label from “Archived” to “Inactive only”; user pulled the change and confirmed all working. Code commit: `4d3040e`. |
| ENH-059 | Catalog / Products | Product List | Price-range filter | High | Completed | Added minimum and maximum selling-price filters using the default variant's selling price, matching the Product List Price column. Both inputs are non-negative number fields with 1-peso spinner steps and 0.00 placeholders; bounds are inclusive and invalid/negative query values are ignored. User verified minimum and maximum filtering works. Implementation commits: `cddf1bc`, `9474e59`; tests added in `ba4af2a`. |
| ENH-060 | Catalog / Products | Product List | Display and filter product settings: expiry tracking, tax type (VAT taxable, VAT-exempt, zero-rated), Senior/PWD 20% eligibility, and BNPC 5% eligibility | High | Completed | Added columns and server-side filters for all four product settings. Tests cover tax-type choices, invalid values, display, and combined filtering. User verified the UI and confirmed `python manage.py test apps.catalog` passed (78 tests). Implementation commits: `8ff61b1`, `e58530d`, `0b3256e`, `3b58c4d`; tests: `2f1f6f5`, `0e18e8a`, `5cecae0`. |
| ENH-061 | Catalog / Products | Product List | Batch-tracking filter | High | Completed | Added server-side Batch-tracked / Not batch-tracked filtering to Product List. Added tests for both filter states and invalid values. User verified `python manage.py test apps.catalog`: 84 tests passed. Implementation: `c35531e`; tests: `af29d80`. |
| ENH-062 | Catalog / Products | Product List | Improved product image presentation | High | Completed | Standardized responsive thumbnails, accessible product-name alt text, placeholder treatment, and click-to-preview modal. Preview sizing now constrains images within the modal using responsive dimensions and `object-fit: contain`. User verified the display and reported `python manage.py test apps.core` (16 tests) and `python manage.py test apps.catalog` (84 tests) passed. Fix commits: `79de039`, `6cfc2c8`, `c526dd0`. |
| ENH-063 | Catalog / Products | Product List | Bulk archive/restore with safe confirmation | High | Completed | Added permission-protected bulk archive/restore with per-product audit logging, default-variant status synchronization, selection count, current-page Select All, Bootstrap confirmation modal, and processing feedback. User verified archive/restore UI; `python manage.py test apps.catalog` passed (89 tests). Implementation commits: `c6cc086`, `4fe2890`, `d4d1fcd`, `0c341d6`, `4a94f4c`, `10dc682`, `55432f8`; test correction: `ecc0fb5`. |
| ENH-064 | Catalog / Products | Product List | Filtered product exports | High | Completed | CSV/Excel/PDF exports support the Product List fields, active filters/sorting, and selected-product exports. PDF now downloads as an attachment, matching CSV/Excel behavior. User verified all export workflows successfully. |
| ENH-065 | Catalog / Products | Product Add/Edit | Review and refine product field grouping | High | Completed | Product form redesigned with responsive, clearly grouped sections for product information, identification, units, pricing, tax, inventory, image, and status. |
| ENH-066 | Catalog / Products | Product Add/Edit | Improve SKU and barcode handling | High | Planned |  |
| ENH-067 | Catalog / Products | Product Add/Edit | Barcode generation preview | High | Planned |  |
| ENH-068 | Catalog / Products | Product Add/Edit | Improve unit-of-measure selection and conversion clarity | High | Planned |  |
| ENH-069 | Catalog / Products | Product Add/Edit | Improve product variant management | High | Planned |  |
| ENH-070 | Catalog / Products | Product Add/Edit | Show cost, selling price, and margin clearly where permitted | High | Planned |  |
| ENH-071 | Catalog / Products | Product Add/Edit | Improve image upload and preview | High | Completed | Product form includes an image preview as part of the redesigned product form. |
| ENH-072 | Catalog / Products | Product Add/Edit | Clarify inventory tracking settings | High | Planned |  |
| ENH-073 | Catalog / Products | Product Add/Edit | Preserve existing product validation and save behavior | High | Planned |  |
| ENH-074 | Catalog / Products | Catalog Administration | Review Category management UX | Medium | Planned |  |
| ENH-075 | Catalog / Products | Catalog Administration | Review Subcategory management UX | Medium | Planned |  |
| ENH-076 | Catalog / Products | Catalog Administration | Review Brand management UX | Medium | Planned |  |
| ENH-077 | Catalog / Products | Catalog Administration | Review Unit-of-Measure management UX | Medium | Planned |  |
| ENH-078 | Catalog / Products | Catalog Administration | Improve product import workflow and validation feedback | Medium | Planned |  |
| ENH-079 | Catalog / Products | Catalog Administration | Improve import error report with row-level reasons | Medium | Planned |  |
| ENH-080 | Catalog / Products | Catalog Administration | Review Product Cleanup workflow and eligibility filters | Medium | Completed | Product Cleanup supports search, All/Safe/Protected eligibility filters, pagination, safe selection, protected-item safeguards, confirmation, execution-time rechecks, and audit logging. Product deletion test suite passed (34 tests). |
| ENH-081 | Inventory | Stock Overview | Searchable multi-select Warehouse filter | High | Planned |  |
| ENH-082 | Inventory | Stock Overview | Searchable multi-select Category/Subcategory filters | High | Planned |  |
| ENH-083 | Inventory | Stock Overview | Searchable multi-select Brand filter | High | Planned |  |
| ENH-084 | Inventory | Stock Overview | In Stock / Low Stock / Out of Stock filters | High | Planned |  |
| ENH-085 | Inventory | Stock Overview | Expiry status filters | High | Planned |  |
| ENH-086 | Inventory | Stock Overview | Batch filters | High | Planned |  |
| ENH-087 | Inventory | Stock Overview | Sortable stock columns | High | Planned |  |
| ENH-088 | Inventory | Stock Overview | Stock valuation display where appropriate | High | Planned |  |
| ENH-089 | Inventory | Stock Overview | Useful stock summary cards | High | Planned |  |
| ENH-090 | Inventory | Stock Movements | Filter by movement type | Medium | Planned |  |
| ENH-091 | Inventory | Stock Movements | Filter by warehouse | Medium | Planned |  |
| ENH-092 | Inventory | Stock Movements | Filter by product | Medium | Planned |  |
| ENH-093 | Inventory | Stock Movements | Date-range filtering | Medium | Planned |  |
| ENH-094 | Inventory | Stock Movements | Reference number search | Medium | Planned |  |
| ENH-095 | Inventory | Stock Movements | Sortable movement history | Medium | Planned |  |
| ENH-096 | Inventory | Stock Movements | Clear movement descriptions and references | Medium | Planned |  |
| ENH-097 | Inventory | Stock Movements | Export filtered movement history | Medium | Planned |  |
| ENH-098 | Inventory | Transfers & Counts | Transfer filters for source/destination warehouse and status | Medium | Planned |  |
| ENH-099 | Inventory | Transfers & Counts | Clear transfer status and approval/receiving workflow | Medium | Planned |  |
| ENH-100 | Inventory | Transfers & Counts | Clear partial receiving quantities and remaining quantities | Medium | Planned |  |
| ENH-101 | Inventory | Transfers & Counts | Physical count filters by warehouse and status | Medium | Planned |  |
| ENH-102 | Inventory | Transfers & Counts | Improve count-entry interface | Medium | Planned |  |
| ENH-103 | Inventory | Transfers & Counts | Highlight stock variances | Medium | Planned |  |
| ENH-104 | Inventory | Transfers & Counts | Show expected versus counted quantities clearly | Medium | Planned |  |
| ENH-105 | Inventory | Transfers & Counts | Review count approval workflow | Medium | Planned |  |
| ENH-106 | Inventory | Transfers & Counts | Improve physical count reports | Medium | Planned |  |
| ENH-107 | Inventory | Additional Inventory | Expiry Monitoring | High | Planned |  |
| ENH-108 | Inventory | Additional Inventory | Stock Adjustments | High | Planned |  |
| ENH-109 | Inventory | Additional Inventory | Stock Alerts | High | Planned |  |
| ENH-110 | Inventory | Additional Inventory | Reorder Suggestions | High | Planned |  |
| ENH-111 | Inventory | Additional Inventory | Inventory Valuation Reports | High | Planned |  |
| ENH-112 | Inventory | Additional Inventory | Inventory Aging Reports | High | Planned |  |
| ENH-113 | Suppliers | Supplier Management | Searchable supplier list | Medium | Planned |  |
| ENH-114 | Suppliers | Supplier Management | Active/Inactive filter | Medium | Planned |  |
| ENH-115 | Suppliers | Supplier Management | Location filter where useful | Medium | Planned |  |
| ENH-116 | Suppliers | Supplier Management | Improve supplier details page | Medium | Planned |  |
| ENH-117 | Suppliers | Supplier Management | Supplier product catalog and supplier-specific product codes | Medium | Planned |  |
| ENH-118 | Suppliers | Supplier Management | Supplier purchase history | Medium | Planned |  |
| ENH-119 | Suppliers | Supplier Management | Outstanding payable visibility where applicable | Medium | Planned |  |
| ENH-120 | Suppliers | Supplier Management | Improve supplier contact information | Medium | Planned |  |
| ENH-121 | Suppliers | Supplier Management | Supplier performance summary | Medium | Planned |  |
| ENH-122 | Purchasing | Purchase Orders | Searchable supplier filter | High | Planned |  |
| ENH-123 | Purchasing | Purchase Orders | Warehouse filter | High | Planned |  |
| ENH-124 | Purchasing | Purchase Orders | Status filter | High | Planned |  |
| ENH-125 | Purchasing | Purchase Orders | Date-range filter | High | Planned |  |
| ENH-126 | Purchasing | Purchase Orders | Purchase order number search | High | Planned |  |
| ENH-127 | Purchasing | Purchase Orders | Sortable columns | High | Planned |  |
| ENH-128 | Purchasing | Purchase Orders | Improve purchase order creation workflow | High | Planned |  |
| ENH-129 | Purchasing | Purchase Orders | Improve product search within purchase orders | High | Planned |  |
| ENH-130 | Purchasing | Purchase Orders | Clear quantity, cost, and totals presentation | High | Planned |  |
| ENH-131 | Purchasing | Receiving & Returns | Improve receiving interface | Medium | Planned |  |
| ENH-132 | Purchasing | Receiving & Returns | Show partial receiving status and remaining quantities | Medium | Planned |  |
| ENH-133 | Purchasing | Receiving & Returns | Batch and expiry-date entry during receiving | Medium | Planned |  |
| ENH-134 | Purchasing | Receiving & Returns | Highlight receiving discrepancies | Medium | Planned |  |
| ENH-135 | Purchasing | Receiving & Returns | Improve receiving history | Medium | Planned |  |
| ENH-136 | Purchasing | Receiving & Returns | Filter purchase returns by supplier, order, and status | Medium | Planned |  |
| ENH-137 | Purchasing | Receiving & Returns | Improve purchase return workflow and quantity/value visibility | Medium | Planned |  |
| ENH-138 | Sales / POS | POS Workflow | Improve product search and barcode scanning | High | Planned |  |
| ENH-139 | Sales / POS | POS Workflow | Improve mobile barcode/manual input | High | Planned |  |
| ENH-140 | Sales / POS | POS Workflow | Product category navigation | High | Planned |  |
| ENH-141 | Sales / POS | POS Workflow | Product image display where useful | High | Planned |  |
| ENH-142 | Sales / POS | POS Workflow | Improve cart layout and quantity adjustments | High | Planned |  |
| ENH-143 | Sales / POS | POS Workflow | Clear discount presentation | High | Planned |  |
| ENH-144 | Sales / POS | POS Workflow | Improve split-payment interface | High | Planned |  |
| ENH-145 | Sales / POS | POS Workflow | Clearly show amount due, balance, and change | High | Planned |  |
| ENH-146 | Sales / POS | POS Workflow | Improve digital payment proof upload experience | High | Planned |  |
| ENH-147 | Sales / POS | POS Workflow | Prevent duplicate checkout | High | Planned |  |
| ENH-148 | Sales / POS | POS Workflow | Improve held-sale management | High | Planned |  |
| ENH-149 | Sales / POS | POS Workflow | Improve customer selection | High | Planned |  |
| ENH-150 | Sales / POS | POS Workflow | Review complete mobile checkout usability | High | Planned |  |
| ENH-151 | Sales / POS | Sales List & Receipts | Searchable customer filter | High | Planned |  |
| ENH-152 | Sales / POS | Sales List & Receipts | Cashier filter | High | Planned |  |
| ENH-153 | Sales / POS | Sales List & Receipts | Payment method filter | High | Planned |  |
| ENH-154 | Sales / POS | Sales List & Receipts | Sale status filter | High | Planned |  |
| ENH-155 | Sales / POS | Sales List & Receipts | Date-range filter | High | Planned |  |
| ENH-156 | Sales / POS | Sales List & Receipts | Reference number search | High | Planned |  |
| ENH-157 | Sales / POS | Sales List & Receipts | Sortable sales columns | High | Planned |  |
| ENH-158 | Sales / POS | Sales List & Receipts | Improve receipt preview and printing | High | Planned |  |
| ENH-159 | Sales / POS | Returns & Payment Proofs | Improve sales return interface | Medium | Planned |  |
| ENH-160 | Sales / POS | Returns & Payment Proofs | Search original transaction | Medium | Planned |  |
| ENH-161 | Sales / POS | Returns & Payment Proofs | Clearly show return eligibility | Medium | Planned |  |
| ENH-162 | Sales / POS | Returns & Payment Proofs | Improve returned quantity handling | Medium | Planned |  |
| ENH-163 | Sales / POS | Returns & Payment Proofs | Clearly show refund method and return history | Medium | Planned |  |
| ENH-164 | Sales / POS | Returns & Payment Proofs | Improve payment proof preview | Medium | Planned |  |
| ENH-165 | Sales / POS | Returns & Payment Proofs | Payment proof filters by method, store, and status | Medium | Planned |  |
| ENH-166 | Sales / POS | Returns & Payment Proofs | Improve approval/rejection workflow and rejection reason visibility | Medium | Planned |  |
| ENH-167 | Sales / POS | Returns & Payment Proofs | Ensure payment proof actions are audited | Medium | Planned |  |
| ENH-168 | Customers | Customer Management | Searchable customer list | Medium | Planned |  |
| ENH-169 | Customers | Customer Management | Customer type filter | Medium | Planned |  |
| ENH-170 | Customers | Customer Management | Active/Inactive filter | Medium | Planned |  |
| ENH-171 | Customers | Customer Management | Improve customer details page | Medium | Planned |  |
| ENH-172 | Customers | Customer Management | Customer purchase history | Medium | Planned |  |
| ENH-173 | Customers | Customer Management | Customer lifetime spending summary | Medium | Planned |  |
| ENH-174 | Customers | Customer Management | Outstanding balance visibility where applicable | Medium | Planned |  |
| ENH-175 | Customers | Customer Management | Loyalty points history | Medium | Planned |  |
| ENH-176 | Customers | Customer Management | Improve customer selection in POS | Medium | Planned |  |
| ENH-177 | Customers | Customer Management | Customer import/export | Medium | Planned |  |
| ENH-178 | Promotions | Promotion Management | Searchable product filter | Medium | Planned |  |
| ENH-179 | Promotions | Promotion Management | Searchable category filter | Medium | Planned |  |
| ENH-180 | Promotions | Promotion Management | Store filter | Medium | Planned |  |
| ENH-181 | Promotions | Promotion Management | Promotion status filter | Medium | Planned |  |
| ENH-182 | Promotions | Promotion Management | Date-range filter | Medium | Planned |  |
| ENH-183 | Promotions | Promotion Management | Improve promotion creation workflow | Medium | Planned |  |
| ENH-184 | Promotions | Promotion Management | Clear promotion coverage display | Medium | Planned |  |
| ENH-185 | Promotions | Promotion Management | Improve conflict warnings | Medium | Planned |  |
| ENH-186 | Promotions | Promotion Management | Clear activation status | Medium | Planned |  |
| ENH-187 | Promotions | Promotion Management | Improve promotion performance reports | Medium | Planned |  |
| ENH-188 | Promotions | Promotion Management | Improve discount presentation in POS | Medium | Planned |  |
| ENH-189 | Expenses | Expense Management | Searchable expense category | Medium | Planned |  |
| ENH-190 | Expenses | Expense Management | Store/branch filter | Medium | Planned |  |
| ENH-191 | Expenses | Expense Management | Payment method filter | Medium | Planned |  |
| ENH-192 | Expenses | Expense Management | Date-range filter | Medium | Planned |  |
| ENH-193 | Expenses | Expense Management | Approval status filter if workflow is introduced | Medium | Planned |  |
| ENH-194 | Expenses | Expense Management | Improve expense creation | Medium | Planned |  |
| ENH-195 | Expenses | Expense Management | Receipt attachment preview | Medium | Planned |  |
| ENH-196 | Expenses | Expense Management | Expense summary cards | Medium | Planned |  |
| ENH-197 | Expenses | Expense Management | Monthly expense reports | Medium | Planned |  |
| ENH-198 | Expenses | Expense Management | Export filtered expenses | Medium | Planned |  |
| ENH-199 | Stores / Branches / Warehouses | Administration | Improve store management interface | Medium | Planned |  |
| ENH-200 | Stores / Branches / Warehouses | Administration | Improve branch details | Medium | Planned |  |
| ENH-201 | Stores / Branches / Warehouses | Administration | Searchable store and warehouse dropdowns | Medium | Planned |  |
| ENH-202 | Stores / Branches / Warehouses | Administration | Improve warehouse assignment | Medium | Planned |  |
| ENH-203 | Stores / Branches / Warehouses | Administration | Clear active/inactive status | Medium | Planned |  |
| ENH-204 | Stores / Branches / Warehouses | Administration | Improve default warehouse configuration | Medium | Planned |  |
| ENH-205 | Stores / Branches / Warehouses | Administration | Branch-level reporting | Medium | Planned |  |
| ENH-206 | Stores / Branches / Warehouses | Administration | Improve store settings presentation | Medium | Planned |  |
| ENH-207 | Stores / Branches / Warehouses | Administration | Clarify store-level configuration | Medium | Planned |  |
| ENH-208 | Accounts / Users / Permissions | User & Access Management | Searchable user list | Medium | Planned |  |
| ENH-209 | Accounts / Users / Permissions | User & Access Management | Role filter | Medium | Planned |  |
| ENH-210 | Accounts / Users / Permissions | User & Access Management | Store/branch filter | Medium | Planned |  |
| ENH-211 | Accounts / Users / Permissions | User & Access Management | Active/Inactive filter | Medium | Planned |  |
| ENH-212 | Accounts / Users / Permissions | User & Access Management | Improve user profile | Medium | Planned |  |
| ENH-213 | Accounts / Users / Permissions | User & Access Management | Improve role assignment UX | Medium | Planned |  |
| ENH-214 | Accounts / Users / Permissions | User & Access Management | Clear permission descriptions | Medium | Planned |  |
| ENH-215 | Accounts / Users / Permissions | User & Access Management | Improve role-based navigation | Medium | Planned |  |
| ENH-216 | Accounts / Users / Permissions | User & Access Management | Improve access management | Medium | Planned |  |
| ENH-217 | Accounts / Users / Permissions | User & Access Management | Review password and account security UX | Medium | Planned |  |
| ENH-218 | Audit Logs | Audit & Traceability | Filter by user | Medium | Planned |  |
| ENH-219 | Audit Logs | Audit & Traceability | Filter by module | Medium | Planned |  |
| ENH-220 | Audit Logs | Audit & Traceability | Filter by action | Medium | Planned |  |
| ENH-221 | Audit Logs | Audit & Traceability | Date-range filter | Medium | Planned |  |
| ENH-222 | Audit Logs | Audit & Traceability | Search by reference or affected record | Medium | Planned |  |
| ENH-223 | Audit Logs | Audit & Traceability | Improve before-and-after presentation | Medium | Planned |  |
| ENH-224 | Audit Logs | Audit & Traceability | Improve audit detail view | Medium | Planned |  |
| ENH-225 | Audit Logs | Audit & Traceability | Export filtered audit history | Medium | Planned |  |
| ENH-226 | Audit Logs | Audit & Traceability | Verify important business actions are audited | Medium | Planned |  |
| ENH-227 | Dashboard & Reports | Reporting & Analytics | Consistent report filters | Medium | Planned |  |
| ENH-228 | Dashboard & Reports | Reporting & Analytics | Searchable multi-select filters where useful | Medium | Planned |  |
| ENH-229 | Dashboard & Reports | Reporting & Analytics | Date-range presets | Medium | Planned |  |
| ENH-230 | Dashboard & Reports | Reporting & Analytics | Store/branch comparison | Medium | Planned |  |
| ENH-231 | Dashboard & Reports | Reporting & Analytics | Improve charts and visual summaries | Medium | Planned |  |
| ENH-232 | Dashboard & Reports | Reporting & Analytics | Improve report tables | Medium | Planned |  |
| ENH-233 | Dashboard & Reports | Reporting & Analytics | Ensure exports respect active filters | Medium | Planned |  |
| ENH-234 | Dashboard & Reports | Reporting & Analytics | Printable reports | Medium | Planned |  |
| ENH-235 | Dashboard & Reports | Reporting & Analytics | Role-appropriate dashboard metrics | Medium | Planned |  |
| ENH-236 | Dashboard & Reports | Reporting & Analytics | Avoid exposing metrics without permission | Medium | Planned |  |
| ENH-237 | Cross-Module | Shared Capabilities | Global search across products, customers, suppliers, and transactions | Medium | Planned |  |
| ENH-238 | Cross-Module | Shared Capabilities | Saved filters for frequently used filter combinations | Medium | Planned |  |
| ENH-239 | Cross-Module | Shared Capabilities | Recent records / recently viewed items | Medium | Planned |  |
| ENH-240 | Cross-Module | Shared Capabilities | Safe bulk operations where appropriate | Medium | Planned |  |
| ENH-241 | Cross-Module | Shared Capabilities | Consistent CSV, Excel, and PDF export behavior | Medium | Planned |  |
| ENH-242 | Cross-Module | Shared Capabilities | Relevant low-stock, expiry, and operational notifications | Medium | Planned |  |
| ENH-243 | Cross-Module | Shared Capabilities | Role-based dashboard customization | Medium | Planned |  |
| ENH-244 | Cross-Module | Shared Capabilities | Keyboard shortcuts for frequent workflows | Medium | Planned |  |
| ENH-245 | Cross-Module | Shared Capabilities | Record activity history for important changes | Medium | Planned |  |
| ENH-246 | Cross-Module | Shared Capabilities | Consistent responsive behavior across modules | Medium | Planned |  |
| ENH-247 | Technical Quality | Architecture & Performance | Consistent server-side filtering architecture | High | Planned |  |
| ENH-248 | Technical Quality | Architecture & Performance | Consistent server-side sorting architecture | High | Planned |  |
| ENH-249 | Technical Quality | Architecture & Performance | Reusable searchable multi-select component | High | Planned |  |
| ENH-250 | Technical Quality | Architecture & Performance | Reusable date-range filter component | High | Planned |  |
| ENH-251 | Technical Quality | Architecture & Performance | Reusable status filter component | High | Planned |  |
| ENH-252 | Technical Quality | Architecture & Performance | Reusable table/toolbar/pagination components | High | Planned |  |
| ENH-253 | Technical Quality | Architecture & Performance | Reusable confirmation dialogs | High | Planned |  |
| ENH-254 | Technical Quality | Architecture & Performance | Consistent URL query parameter conventions | High | Planned |  |
| ENH-255 | Technical Quality | Architecture & Performance | Review query efficiency and prevent N+1 queries | High | Planned |  |
| ENH-256 | Technical Quality | Architecture & Performance | Add database indexes for proven high-use filter/sort fields | High | Planned |  |
| ENH-257 | Technical Quality | Architecture & Performance | Server-side validation for all important operations | High | Planned |  |
| ENH-258 | Technical Quality | Architecture & Performance | Preserve permissions and store/branch scoping in every query | High | Planned |  |
| ENH-259 | Technical Quality | Architecture & Performance | Test large datasets and server-side pagination | High | Planned |  |
| ENH-260 | Technical Quality | Architecture & Performance | Maintain MySQL/MariaDB compatibility | High | Planned |  |
| ENH-261 | Testing & Release Quality | Regression & Verification | Automated tests for filtering combinations | High | Planned |  |
| ENH-262 | Testing & Release Quality | Regression & Verification | Automated tests for sorting and pagination | High | Planned |  |
| ENH-263 | Testing & Release Quality | Regression & Verification | Automated tests for exports respecting filters | High | Planned |  |
| ENH-264 | Testing & Release Quality | Regression & Verification | Permission and store-scope regression tests | High | Planned |  |
| ENH-265 | Testing & Release Quality | Regression & Verification | Test important workflows on desktop | High | Planned |  |
| ENH-266 | Testing & Release Quality | Regression & Verification | Test important workflows on mobile | High | Planned |  |
| ENH-267 | Testing & Release Quality | Regression & Verification | Check related modules for regressions after shared-component changes | High | Planned |  |
| ENH-268 | Testing & Release Quality | Regression & Verification | Run Django system checks and relevant test suites before completion | High | Planned |  |
| ENH-269 | Testing & Release Quality | Regression & Verification | Update enhancement backlog after each completed task | High | Planned |  |
| ENH-270 | Offline-First (Future) | Architecture Planning | Document offline-first requirements and constraints | Future | Planned |  |
| ENH-271 | Offline-First (Future) | Architecture Planning | Evaluate local data storage strategy | Future | Planned |  |
| ENH-272 | Offline-First (Future) | Architecture Planning | Plan offline POS transaction capture | Future | Planned |  |
| ENH-273 | Offline-First (Future) | Architecture Planning | Plan transaction synchronization and retry behavior | Future | Planned |  |
| ENH-274 | Offline-First (Future) | Architecture Planning | Define conflict detection and resolution rules | Future | Planned |  |
| ENH-275 | Offline-First (Future) | Architecture Planning | Show clear synchronization status to users | Future | Planned |  |
| ENH-276 | Offline-First (Future) | Architecture Planning | Plan recovery behavior for interrupted synchronization | Future | Planned |  |
| ENH-277 | Catalog / Products | Product Add/Edit | Dependent Category → Subcategory dropdown with server-side validation | High | Completed | Product form loads subcategories for the selected category and validates that the selected subcategory belongs to that category. |
| ENH-278 | Sales / POS | Receipt & Printing | Standardize receipt printing behavior and print layout for 80 mm thermal printers | High | Planned | Keep browser print dialog as the initial supported workflow; ensure clean 80 mm output, sensible page margins, readable item descriptions, totals, and cutter-friendly layout. |
| ENH-279 | Sales / POS | Receipt & Printing | Evaluate supported thermal receipt printer hardware and connectivity | High | Planned | Assess reliable ESC/POS-compatible 80 mm printers, USB/LAN connectivity, Windows drivers, cutter, local warranty, and availability of consumables/spare parts in the Philippines. Do not hard-code one printer brand/model. |
| ENH-280 | Sales / POS | Receipt & Printing | Plan direct/local thermal printing for hosted deployments | Medium | Planned | Browser printing remains the baseline. Evaluate a local print agent or other secure bridge for cloud-hosted deployments where the printer is attached to the customer's workstation or local network. |
| ENH-281 | Sales / POS | Philippine Tax & Invoicing | Conduct a BIR compliance gap assessment for POS invoices and electronic invoicing | Critical | In Progress | Refreshed assessment on 15 Dec 2026. See `docs/BIR_POS_INVOICING_COMPLIANCE_ASSESSMENT.md`. Engineering assessment remains preliminary and requires CPA/tax-specialist and taxpayer-specific BIR/eAccReg validation. ENH-282 seller identity foundation is now implemented and user-tested; invoice configuration and issuance work proceeds under ENH-283/ENH-315. |
| ENH-282 | Sales / POS | Philippine Tax & Invoicing | Review and complete seller identity and registration details used on invoices | Critical | Completed | Seller identity and branch registration forms, required-field validation, verification prerequisites, precise missing-requirement feedback, audited permission-protected verification and responsive form layout implemented. User confirmed the latest targeted store test suite passed: 47 tests in 13.902s (reported 15 Dec 2026). This completes the current ENH-282 scope; private document storage, actual BIR approval records and terminal/invoice-series configuration are tracked separately under ENH-315. Taxpayer-specific CPA/BIR validation remains required. |
| ENH-283 | Sales / POS | Philippine Tax & Invoicing | Review invoice document type, numbering, sequencing, and branch controls | Critical | In Progress | Step 1 implemented and user-tested: Sale persists its issuing POSTerminal and checkout revalidates the terminal/session-bound lease transactionally; user reported 141 `apps.sales` tests passed. Step 2 logical schema/lifecycle agreed and documented. First model slice pushed but not yet user-tested: added taxpayer/branch/terminal-scoped RegulatoryApproval and InvoiceSeries models, database scope/range/cursor/threshold constraints, model validation, dedicated permissions, migrations `stores.0011` and `sales.0009`, and focused tests. Configuration UI, audited verification/activation services, concurrency-safe activation, exhaustion notifications/renewal workflow and official serial allocation remain pending. Final serial identity and legal issuance boundary still require taxpayer-specific authorization and CPA/BIR validation. See `docs/ENH-283_INVOICE_NUMBERING_AND_SERIES_DESIGN.md`.
| ENH-284 | Sales / POS | Philippine Tax & Invoicing | Add and validate buyer information required for applicable invoice types | High | Planned | Assess buyer registered name, address, TIN, and other required details, including thresholds or transaction-specific cases. Make fields configurable and validate according to applicable rules. |
| ENH-285 | Sales / POS | Philippine Tax & Invoicing | Audit VAT and sales classification breakdown on invoices | Critical | In Progress | Checkout now rejects invalid product tax classifications (commit 9aadefd); receipt reporting identifies unclassified legacy lines and reconciliation differences (commits dfe3f1a, 62c88ee). User reported a successful 136-test run on 14 Dec 2026 during receipt work; confirm the exact test command/scope and verify the new safeguard tests locally. Complete VATable, exempt, zero-rated, discounts, rounding, mixed-line and receipt reconciliation review before completion. |
| ENH-286 | Sales / POS | Philippine Tax & Invoicing | Review Senior Citizen, PWD, and other statutory discount documentation and invoice presentation | Critical | Planned | Verify eligibility, required customer details/identifiers, discount computation, VAT treatment, allocation, and required invoice annotations against current rules. Preserve existing POS discount controls and test mixed/eligible items. |
| ENH-287 | Sales / POS | Philippine Tax & Invoicing | Implement required invoice data retention, immutable issued records, and reprint identification | High | Planned | Preserve issued invoice contents and audit reprints; distinguish an original issuance from a duplicate/reprint and follow applicable retention and recordkeeping rules. |
| ENH-288 | Sales / POS | Philippine Tax & Invoicing | Review voids, cancellations, returns, refunds, and credit/debit note workflows | Critical | Planned | Determine the correct document and adjustment process for each case. Never silently overwrite or delete an issued invoice; retain links to original transactions and a complete audit trail. |
| ENH-289 | Sales / POS | Philippine Tax & Invoicing | Design structured electronic invoice data and BIR transmission capability where applicable | Critical | Planned | Assess required data format, generation, validation, secure transmission, acknowledgments/retries, error handling, and customer delivery under applicable EIS/e-invoicing rules. Scope only after the compliance assessment confirms applicability. |
| ENH-290 | Sales / POS | Philippine Tax & Invoicing | Review CAS/POS registration, accreditation, authorization, and software-version obligations | Critical | Planned | Establish the applicable BIR registration/approval process for the product and customer deployment model; document vendor and taxpayer responsibilities, required records, testing, and change/version controls. Confirm with BIR/qualified tax adviser. |
| ENH-291 | Sales / POS | Receipt & Printing | Audit existing receipt template, data sources, and checkout tax calculations before redesign | High | Completed | Audited `templates/sales/receipt.html`, `apps/sales/views.py`, `apps/sales/services.py`, and store settings. Existing 80 mm browser-print receipt includes basic seller, transaction, item, aggregate discount/VAT, payment, change, and loyalty details. Gaps documented: statutory discount breakdown and beneficiary identifiers/signature area, VATable/exempt/zero-rated breakdown, complete buyer/seller registration data, controlled invoice series, transaction-time snapshots, and explicit REPRINT marking. Checkout supports VAT-inclusive/exclusive prices and product tax type, but senior/PWD/customer discount amounts are currently initialized to zero in line preparation. No code changes made; validate legal requirements before modifying tax logic. |
| ENH-292 | Sales / POS | Receipt & Printing | Redesign receipt/invoice print view with complete transaction and tax breakdowns | High | Planned | Implement only after ENH-281 to ENH-291 clarify applicable requirements. Keep browser print workflow, support 80 mm thermal layout, and provide a readable full-page invoice/printable version where needed. |
| ENH-293 | Sales / POS | Cashier Readings & Day Closing | Implement X-Reading / cashier accountability report | High | Planned | Generate non-resetting, on-demand shift readings with cashier/terminal/store scope, transaction totals, payment-method breakdown, discounts, voids, returns/refunds, and reconciliation totals. Preserve historical readings and access controls. Align with applicable BIR requirements and cashier operations. |
| ENH-294 | Sales / POS | Cashier Readings & Day Closing | Implement Z-Reading / end-of-day closing report | Critical | Planned | Generate a controlled business-day closing report with a monotonic Z-counter, sales classifications, VAT breakdown, payment methods, discounts, voids/returns/refunds, accumulated grand totals, and reconciliation. Prevent backdated transactions/adjustments for a closed sales operation date; define authorized reopening/correction procedures with audit trail. Reprints must not advance the Z-counter. Validate current BIR requirements before release. |
| ENH-295 | Sales / POS | Cashier Readings & Day Closing | Design cashier shift opening, handover, and cash reconciliation workflow | High | Planned | Track cashier sessions, opening float, cash sales, cash-in/out, expected cash, counted cash, over/short variance, handover, and supervisor approval. Support multiple cashiers/shifts per store without mixing accountability. |
| ENH-296 | Sales / POS | Cashier Readings & Day Closing | Build daily sales summary and backend tax reports | Critical | Planned | Provide store/branch and business-date summaries with VATable, VAT-exempt, zero-rated sales, VAT amount, discounts, payment methods, adjustments, and statutory discount reports as applicable. Reconcile totals to issued invoices and X/Z readings. |
| ENH-297 | Sales / POS | Cashier Readings & Day Closing | Maintain electronic journal for invoices and sales adjustments | Critical | Planned | Assess and implement a tamper-evident, exportable electronic journal for issued invoices, supplementary/adjustment documents, voids, cancellations, returns/refunds, and required sales readings. Confirm applicability and format under current BIR rules; account for any e-invoicing exemption. |
| ENH-298 | Sales / POS | Cashier Readings & Day Closing | Add controlled reprint and audit trail for X/Z readings | High | Planned | Allow authorized reprinting of historical readings with clear REPRINT identification, original generation timestamp, business date, counter, and user audit trail. Reprints must not create a new reading or increment the Z-counter. |
| ENH-299 | Customers / Customer Portal (Future) | Customer Self-Service | Design a customer registration portal and profile management | Future | Planned | Provide a customer-facing registration flow for customers to create/manage their profile and supply only information needed for identified purposes. Support guest checkout where appropriate; customer portal registration must not be required for ordinary purchases. |
| ENH-300 | Customers / Customer Portal (Future) | Privacy & Consent | Implement privacy notice, consent records, and customer privacy controls | Future | Planned | Present a clear privacy notice at collection; record notice/version, purpose, timestamp, and consent choices. Separate optional marketing consent from account/loyalty processing; provide preference withdrawal and processes for applicable data-subject requests, retention/deletion, access controls, and breach/security handling. Validate against the Philippine Data Privacy Act and NPC guidance with a privacy professional. |
| ENH-301 | Customers / Loyalty (Future) | Membership Identification | Design physical and digital customer membership cards | Future | Planned | Support a physical card and digital equivalent linked to a customer membership account. Prefer a unique QR/barcode or secure NFC identifier over relying on a magnetic-stripe swipe; card is an identification/loyalty credential, not a payment card or stored-value instrument. Include issuance, activation, replacement, lost/stolen card blocking, duplicate-account handling, and branch-wide recognition. |
| ENH-302 | Customers / Loyalty (Future) | Points & Rewards | Design a points ledger and loyalty transaction workflow | Future | Planned | Define configurable earn/redeem rules, eligible sales, points calculation/rounding, reversals for voids/returns/refunds, expiry, redemption limits, balance/history, adjustments with approval, and fraud controls. Keep an auditable points ledger rather than directly overwriting a customer balance. |
| ENH-303 | Sales / POS and Customers / Loyalty (Future) | POS Membership Integration | Link membership identification to checkout and receipts | Future | Planned | Allow cashier to scan/enter a membership card identifier or look up a customer using approved identifiers; show membership confirmation and eligible points/rewards, record points earned/redeemed against the sale, and support a safe fallback when a customer has no card. Do not expose unnecessary customer personal data on the POS screen or receipt. |
| ENH-304 | Customers / Customer Portal (Future) | Loyalty Self-Service | Provide customer access to points, transaction history, and preferences | Future | Planned | Let authenticated customers view available points, earning/redemption history, eligible rewards, profile details, and privacy/communication preferences. Apply identity verification, least-privilege access, and privacy-safe display of transaction information. |
| ENH-305 | Sales / POS | Terminal Session Entry | Make terminal selection a dedicated gate before loading the POS workspace | Critical | Completed | Every POS entry from the sidebar or direct URL must first show a terminal-selection screen. Show active terminals for the user's authorized active store; keep occupied terminals visible but disabled with an In Use state; preselect a sensible available/default terminal but require explicit Start POS confirmation. Acquire the existing session-bound terminal lease on the server before exposing checkout. If no terminal is available, explain why and keep sales actions inaccessible. Preserve the existing lease, heartbeat, release, and server-side checkout guards. |
| ENH-306 | Sales / POS | POS Workspace & Navigation | Display the acquired terminal in a compact POS navbar | High | Completed | After successful acquisition, show terminal name/code and, where space allows, store/branch beside the logged-in user. Keep the workspace free of the terminal-selection panel. Provide explicit release/switch-terminal behavior; switching must release the current lease safely before acquiring another. Never rely on client-side display state as authorization. |
| ENH-307 | Sales / POS | POS Workspace & Layout | Build a full-height desktop POS workspace optimized for cart visibility | Critical | Completed | User verified the desktop workspace at normal browser zoom and confirmed the layout looks good. Includes compact navigation, independent product/cart scrolling, persistent checkout totals, anchored checkout actions, and shared Bootstrap confirmation modal for terminal switching. Implementation commits: `ea100cc`, `ddf29c8`, `3fa2271`, `b217f52`, `c6bfbd3`. User visual verification completed; no new test result reported for this enhancement. |
| ENH-308 | Sales / POS | Mobile POS | Provide a touch-friendly responsive POS workflow for phones and tablets | Critical | Completed | User verified the responsive POS layout and reported `python manage.py test apps.sales` passed: 132 tests in 94.138s. Includes compact mobile search, responsive two-column product results (single column on very narrow screens), fixed cart/checkout toggle with item count and total, dedicated cart/checkout view, and tablet landscape split layout. Implementation commits: `1a7a506`, `5f3173d`, `0895598`, `89e88dd`. |
| ENH-309 | Sales / POS | Barcode & Product Entry | Correct mobile Enter/Go handling and reliable barcode submission | Critical | Completed | User verified mobile Enter/Go, the visible Add button, and physical/Bluetooth scanner workflows. Existing exact-code lookup and cart add/increment behavior are preserved. Implementation commits: `1c82935`, `5fbdc74`, `7ea2bc1`, `294f808`. |
| ENH-310 | Sales / POS | Product Search | Add selectable product search fields in the POS | High | Completed | User verified the targeted search fields and confirmed all is working. Supports All fields by default and targeted SKU, product name, barcode, brand, and category searches with partial matching and relevant product details. Preserves store/branch visibility, product eligibility, and barcode-scanner lookup independently of the selected manual-search field. Also fixed the empty selected-products export response discovered during catalog tests. |
| ENH-311 | Sales / POS | Split Payment & Payment Proof | Compact digital payment reference and proof controls into one row | High | Completed | User confirmed GCash, Maya, and bank-transfer reference/proof controls display correctly; required/optional proof behavior, per-digital-split uploads, upload status, thumbnail preview, proof replacement, and camera capture work as expected. Upload status confirms file upload only, not payment verification. User functional verification completed; no full-suite test result claimed. |
| ENH-312 | Sales / POS | POS Quality & Documentation | Verify and document the POS workflow across desktop, tablet, and mobile | High | Planned | Maintain a user-facing POS guide and update it as features are implemented. Test terminal selection/occupied states/session isolation/lease loss, normal and narrow viewports, mobile keyboard Enter/Go, Bluetooth scanner input, All-fields and targeted search, cart behavior, split payments, proof-required and proof-optional stores, checkout, held sales, receipt printing, and relevant permissions/store scoping. Record test commands/results and distinguish implemented behavior from planned behavior in documentation. |
| ENH-313 | Sales / POS | Desktop POS Layout | Place barcode entry and product search controls on one compact horizontal row | High | Completed | User visually verified the compact single-row desktop layout and confirmed it looks good. On desktop widths (1200px and above), barcode/SKU input with Add button and product search selector/input share one horizontal line. Existing barcode/search behavior is preserved; tablet/mobile layout remains unchanged. Implementation commits: `8f33761`, `5b4a014`. |

## Project-wide architecture review — 14 December 2026

A repository-level review was performed against the current master branch, covering project structure, Django settings and URL routing, registered business apps, principal models/services/views, automated-test layout, README, POS guide, BIR assessment, and the 313 existing backlog entries. This is an architecture/documentation review, not a substitute for executing the full test suite or a line-by-line security audit. See [Project Architecture and Development Roadmap](docs/PROJECT_ARCHITECTURE_AND_DEVELOPMENT_ROADMAP.md) for the module inventory, foundations, gaps, risks and proposed sequence.

### New roadmap items

| ID | Module / Area | Category | Enhancement | Priority | Status | Notes / Evidence |
|---|---|---|---|---|---|---|
| ENH-314 | Architecture / Documentation | Project Governance | Establish a project-wide architecture review and development roadmap | High | Completed | Added docs/PROJECT_ARCHITECTURE_AND_DEVELOPMENT_ROADMAP.md and linked it from README. This baseline must be revised as modules are verified and shipped. |
| ENH-315 | Stores / Sales / POS | Taxpayer Registration & Invoice Configuration | Design configurable taxpayer/branch/terminal regulatory registration records and approved invoice-series controls | Critical | In Progress | Models, database constraints, dedicated permissions, audited approval/series lifecycle services, taxpayer-row-locked activation, Regulatory Approvals UI, and Invoice Series list/detail/create/edit/lifecycle/replacement UI are implemented. The Invoice Series UI displays authorized range, usage, remaining numbers and configurable 70/85/95% warning thresholds; access is permission-gated and branch-scoped. Local test verification is pending for the new Invoice Series UI. Exhaustion notification delivery and automatic allocator integration remain future work. Actual official serial identity, legal issuance boundary and CPA/BIR validation remain open; no official invoice numbers are allocated. See `docs/ENH-283_INVOICE_NUMBERING_AND_SERIES_DESIGN.md`. |
| ENH-316 | Stores / Sales / POS | Receipt Policy & Footer | Add configurable customer-facing exchange/return policy text to the receipt | High | Completed | Added store-level enable/text settings, settings-form validation, audit snapshots through StoreForm fields, and conditional escaped display in the 80 mm receipt. User confirmed migration, settings UI, enable/disable behavior and receipt display were tested successfully. |
| ENH-317 | Sales / POS | Receipt & Printing | Display total item quantity on the receipt | High | Completed | Receipt view calculates the sum of sale-line quantities and displays Total quantity after the item lines. User visually verified the receipt and reported `python manage.py test apps.sales.tests.test_receipt_seller_identity` passed: 7 tests in 8.661s. Implementation commits: `cc6f770`, `a97e97b`; test: `bfd200c`. |
| ENH-318 | Core / Documentation | In-app Help & FAQ | Provide searchable, role-accessible help content for verified system workflows | Medium | In Progress | Added authenticated Help & FAQ page, sidebar link for all signed-in roles, searchable topic sections, and initial guidance for setup, VAT pricing, split payments, payment proof, and receipts. Automated tests added; awaiting user pull, Django checks, targeted tests, and UI verification. Expand content alongside verified module enhancements. |
| ENH-319 | Sales / POS | Card Terminal / ECR Integration | Integrate a physical card terminal to send payment amounts from POS and receive verified transaction results | High | Planned |
| ENH-320 | Stores / Business Entity & Branches | Registration Identity & Supporting Documents | Add optional private registration-document attachments for Business Entities and Stores/Branches, with authenticated viewing and audited upload/replacement/removal | High | In Progress | Foundation committed: `RegistrationDocument` model with exactly-one-owner database constraint, one attachment per BusinessEntity or Store, random scoped storage paths, private storage that refuses public URLs, dedicated private root, migration `0012_registration_document`, and initial model/storage tests. Foundation and upload workflow committed: `RegistrationDocument` model/private storage/migration; optional Business Entity and Store/Branch upload fields; PDF/JPG/PNG/WEBP extension and content validation with configured size limit; upload/replacement audit events; replacement preserves registration verification status; initial model/storage and upload-field tests. Awaiting local form/upload test verification. Authorized document viewing, Settings actions and audited removal remain. |
| ENH-321 | Stores / Business Entity & Branches | Permits & Licenses | Manage multiple operational permits/licenses per branch with issuing authority, permit number, issue/validity dates, private supporting documents, renewal history and expiry monitoring | High | Planned | Keep operational permit status separate from taxpayer/branch registration verification. Permit types have their own validity rules; do not assume every document expires. Expiry should flag the permit for review/renewal and must not automatically deactivate the Store/Branch or erase registration verification. Build after ENH-320. | Provider-independent design documented in `docs/POS_CARD_TERMINAL_ECR_INTEGRATION.md`. Investigate Maya first; BDO/BPI are future candidates subject to exact terminal-model/vendor confirmation. Includes cashier workflow, adapter/bridge architecture, payment-attempt states, idempotency, timeout/duplicate/recovery safeguards, security, refunds, reconciliation, vendor discovery checklist, preliminary 15–24 working-day engineering estimate for one provider, and acceptance criteria. No terminal/provider is selected or connected yet. |
| ENH-322 | Accounts / Stores / Core / Operational Modules / POS | Access Control & Multi-Store Operations | Implement explicit user-to-store assignments, a required primary POS store, authorized operational store selection, and server-enforced cross-store boundaries | Critical | Planned | Design agreed 16 Dec 2026. Support one or multiple assigned stores and exactly one active primary store for POS users. POS starts only at the primary store; cashiers cannot self-switch stores; the registered POS terminal must belong to that store. Inventory, purchasing and other operational modules may select only explicitly assigned stores and warehouses within the selected store; transfers require access to both ends. Separate store assignment from module permissions. No-assignment users must not receive unrestricted access. Preserve deliberate elevated cross-store access while still requiring a primary POS store for elevated users who operate POS. Audit assignment/primary-store changes, enforce all boundaries server-side, and preserve historical transaction/store records. See Section 14 of the architecture roadmap.
| ENH-323 | Product / UX / Documentation / QA | End-to-End Product Journey | Define and maintain the complete user journey and user stories from public landing page and onboarding through login, setup, all operational modules, reporting, compliance and release readiness | High | In Progress | Added `docs/END_TO_END_PRODUCT_JOURNEY_AND_USER_STORIES.md`. Establishes personas, target workflows, business rules, UX principles, acceptance criteria, QA/release gates and open product decisions. Distinguishes existing capabilities from planned work; validate commercial onboarding, hosted/self-managed model, subscription and billing decisions before implementation. Keep synchronized with source code, module guides and roadmap.

| ENH-324 | Delivery & Dispatch / Inventory / Sales | Logistics & Fulfillment | Manage internal branch/warehouse deliveries and external customer deliveries with drivers, vehicles, dispatch scheduling, timestamps, proof of delivery, exceptions, expenses and reporting | High | Planned | Approved product direction 16 Dec 2026. Internal delivery coordinates Inventory Transfers without duplicating stock movements; external delivery coordinates Sales Orders/Sales without duplicating sales, payments or stock deductions. Includes reusable driver/vehicle records, scheduling and conflict checks, dispatch/arrival/completion timestamps, partial/failed/returned delivery handling, receiving confirmation, private proof of delivery, audit history, expense reconciliation and reporting. Advanced route planning, notifications and live GPS are later-phase options. See Journey R in docs/END_TO_END_PRODUCT_JOURNEY_AND_USER_STORIES.md and Section 16 of the architecture roadmap. |

| ENH-325 | Ecommerce / Online Store / Order Management / Inventory / Delivery | Omnichannel Commerce & Customer-Selected Fulfillment | Provide customer-facing online storefront with regular and bulk-order journeys, customer accounts/guest checkout, branch selection, default selling-warehouse availability, centralized order management, dedicated staff order queue, payments and delivery/pickup | High | Planned | Approved product direction 16 Dec 2026. Customers choose an eligible branch; online availability uses only that branch's designated default selling/POS warehouse (Warehouse.is_default=True). Secondary warehouse stock is internal until transferred to the selling location. Both regular and bulk orders are submitted online and processed through one Order Management workflow; phone ordering is out of initial scope. A permission-based Online Order Staff role/work queue handles review, confirmation, picking/packing coordination, customer updates and dispatch handoff. Bulk orders may require quotation/customer approval and a configurable preparation lead time (initial planning assumption 1–2 business days, never an unconditional promise). For bulk requests, stock/pricing are reconfirmed and reserved at acceptance/confirmation, not guaranteed merely by submission. First release uses one fulfillment branch per order. See Journey S and Section 17 of the architecture roadmap. |

| ENH-326 | Platform / SaaS / Tenant Administration / UX | Tenant Customization, Branding & Extension Framework | Provide controlled tenant-specific branding, configurable interfaces, business settings, feature activation and approved extensions without fragmenting the shared core platform | High | Planned | Approved product direction 16 Dec 2026. Shared core application and business services with isolated tenant data; self-service branding and supported UI configuration; configurable dashboards/layouts; custom fields and supported workflow settings; subscription-aware feature entitlements; controlled extension points and integration adapters; approval, permission, testing, version-compatibility and audit lifecycle for customer-specific extensions. Do not execute arbitrary customer-supplied code in the shared SaaS environment. Complex requirements may be delivered as paid professional services or optional dedicated enterprise deployments. See Section 18 of the architecture roadmap. |

| ENH-327 | Architecture / SaaS / UX / Documentation | SaaS Platform Architecture, Process Flows & UI/UX Wireframes | Define the multi-tenant SaaS platform context, tenant boundaries, subscription and domain lifecycles, operational process flows, role-based information architecture, low-fidelity UI wireframes, non-functional requirements and future role-based user-manual structure | High | Planned | Approved documentation request 16 Dec 2026. Target architecture and conceptual Mermaid process diagrams and text wireframes are documented in `docs/SAAS_PLATFORM_ARCHITECTURE_PROCESS_FLOWS_AND_UI_WIREFRAMES.md`. This is a design specification, not implemented functionality. Use it to guide phased development and create screenshot-verified user manuals after workflows stabilize. |
