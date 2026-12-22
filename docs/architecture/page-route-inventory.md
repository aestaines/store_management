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
