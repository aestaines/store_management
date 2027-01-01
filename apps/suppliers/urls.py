from django.urls import path as django_path
from apps.core.store_purchasing import guard

from . import views

app_name = "suppliers"

def path(pattern, view, *, name):
    return django_path(pattern, guard(f"{app_name}:{name}", view), name=name)


urlpatterns = [
    path("", views.supplier_list, name="supplier_list"),
    path("new/", views.supplier_create, name="supplier_create"),
    path("<int:pk>/", views.supplier_detail, name="supplier_detail"),
    path("<int:pk>/edit/", views.supplier_edit, name="supplier_edit"),
    path("<int:pk>/toggle/", views.supplier_toggle, name="supplier_toggle"),
    path("<int:pk>/products/new/", views.supplier_product_add, name="supplier_product_add"),
    path("products/<int:pk>/delete/", views.supplier_product_delete, name="supplier_product_delete"),
]
