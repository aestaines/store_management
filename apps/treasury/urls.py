from django.urls import path
from . import views

app_name = "treasury"
urlpatterns = [
    path("", views.index, name="index"),
    path("accounts/new/", views.account_create, name="account_create"),
    path("accounts/deactivate/", views.account_deactivate, name="account_deactivate"),
    path("fund/", views.fund, name="fund"),
    path("transfer/", views.transfer, name="transfer"),
    path("reconcile/", views.reconcile, name="reconcile"),
    path("collections/import/", views.import_collection, name="import_collection"),
    path("deposits/import/", views.import_deposit, name="import_deposit"),
    path("expenses/", views.expense_list, name="expense_list"),
    path("expenses/request/", views.expense_request, name="expense_request"),
    path("expenses/review/", views.expense_review, name="expense_review"),
    path("expenses/pay/", views.expense_pay, name="expense_pay"),
]
