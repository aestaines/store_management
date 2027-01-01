from django.urls import path
from django.core.exceptions import PermissionDenied

from . import views
from .secure_products import protect_catalog_route

app_name = "catalog"


def unavailable(request, **kwargs):
    raise PermissionDenied


urlpatterns = [
    path("brands/<int:pk>/toggle/", unavailable, name="brand_toggle"),
    path("units/<int:pk>/toggle/", unavailable, name="unit_toggle"),
    path("conversions/", unavailable, name="conversion_list"),
    path("conversions/<int:pk>/edit/", unavailable, name="conversion_edit"),
    path("conversions/<int:pk>/delete/", unavailable, name="conversion_remove"),
    path("categories/", views.category_list, name="category_list"),
    path("categories/new/", views.category_create, name="category_create"),
    path("categories/<int:pk>/edit/", views.category_edit, name="category_edit"),
    path("categories/<int:pk>/toggle/", views.category_toggle, name="category_toggle"),
    path("categories/<int:pk>/delete/", views.category_delete, name="category_delete"),

    path("subcategories/", views.subcategory_list, name="subcategory_list"),
    path("subcategories/new/", views.subcategory_create, name="subcategory_create"),
    path("subcategories/<int:pk>/edit/", views.subcategory_edit, name="subcategory_edit"),
    path("subcategories/<int:pk>/toggle/", views.subcategory_toggle, name="subcategory_toggle"),
    path("subcategories/<int:pk>/delete/", views.subcategory_delete, name="subcategory_delete"),

    path("brands/", views.brand_list, name="brand_list"),
    path("brands/new/", views.brand_create, name="brand_create"),
    path("brands/<int:pk>/edit/", views.brand_edit, name="brand_edit"),
    path("brands/<int:pk>/delete/", views.brand_delete, name="brand_delete"),

    path("units/", views.unit_list, name="unit_list"),
    path("units/new/", views.unit_create, name="unit_create"),
    path("units/<int:pk>/edit/", views.unit_edit, name="unit_edit"),
    path("units/<int:pk>/delete/", views.unit_delete, name="unit_delete"),
    path("conversions/new/", views.conversion_create, name="conversion_create"),
    path("conversions/<int:pk>/delete/", views.conversion_delete, name="conversion_delete"),

    path("products/", views.product_list, name="product_list"),
    path("products/bulk-status/", views.product_bulk_status, name="product_bulk_status"),
    path("products/new/", views.product_create, name="product_create"),
    path("products/import/", views.product_import, name="product_import"),
    path("products/import/template/", views.product_import_template, name="product_import_template"),
    path("products/export/pdf/",views.product_export_pdf,name="product_export_pdf"),
    path("products/export/", views.product_export, name="product_export"),
    path("products/cleanup/",views.product_cleanup,name="product_cleanup",),
    path("products/cleanup/confirm/",views.product_cleanup_confirm,name="product_cleanup_confirm",),
    path("products/cleanup/execute/",views.product_cleanup_execute,name="product_cleanup_execute",),
    path("products/<int:pk>/", views.product_detail, name="product_detail"),
    path("products/<int:pk>/edit/", views.product_edit, name="product_edit"),
    path("products/<int:pk>/toggle/", views.product_toggle, name="product_toggle"),
    path("products/<int:pk>/conversions/new/", views.product_conversion_create, name="product_conversion_create"),
    path("products/<int:pk>/variants/new/", views.variant_create, name="variant_create"),
    path("variants/<int:pk>/edit/", views.variant_edit, name="variant_edit"),
    path("variants/<int:pk>/toggle/", views.variant_toggle, name="variant_toggle"),
    path("variants/<int:pk>/barcodes/new/", views.barcode_create, name="barcode_create"),
    path("barcodes/<int:pk>/delete/", views.barcode_delete, name="barcode_delete"),
    path("weighing/", unavailable, name="weighing"),
    path("variants/<int:pk>/label/", views.variant_label, name="variant_label"),
    path("api/variants/search/", views.api_variant_search, name="api_variant_search"),
    path("api/categories/<int:category_id>/subcategories/",views.api_category_subcategories,name="api_category_subcategories",),
]

# Every Catalog route participates in the opt-in fail-closed boundary.
for pattern in urlpatterns:
    pattern.callback = protect_catalog_route(pattern.callback, pattern.name)
