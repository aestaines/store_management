from django.urls import path

from . import views

app_name = "stores"

urlpatterns = [
    path("settings/", views.settings_view, name="settings"),
    path("new/", views.store_create, name="store_create"),
    path("<int:pk>/edit/", views.store_edit, name="store_edit"),
    path("warehouses/new/", views.warehouse_create, name="warehouse_create"),
    path("warehouses/<int:pk>/edit/", views.warehouse_edit, name="warehouse_edit"),
    path("warehouses/<int:pk>/toggle/", views.warehouse_toggle, name="warehouse_toggle"),
]
