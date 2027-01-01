from django.urls import path

from apps.core import store_customers, store_pos
from . import views

app_name = "customers"

urlpatterns = [
    path("", store_customers.guard("customers:customer_list", views.customer_list), name="customer_list"),
    path("new/", store_customers.guard("customers:customer_create", views.customer_create), name="customer_create"),
    path("<int:pk>/", store_customers.guard("customers:customer_detail", views.customer_detail), name="customer_detail"),
    path("<int:pk>/edit/", store_customers.guard("customers:customer_edit", views.customer_edit), name="customer_edit"),
    path("<int:pk>/toggle/", store_customers.guard("customers:customer_toggle", views.customer_toggle), name="customer_toggle"),
    path("api/search/", store_pos.guard("customers:api_search", views.api_search), name="api_search"),
]
