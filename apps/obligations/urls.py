from django.urls import path
from . import views

app_name = "obligations"
urlpatterns = [
    path("", views.payables, name="payables"),
    path("payables/due/", views.set_due, name="set_due"),
    path("payables/pay/", views.settle, name="settle"),
    path("receivables/", views.receivables, name="receivables"),
    path("receivables/register/", views.register, name="register"),
    path("receivables/collect/", views.collect, name="collect"),
]
