from django.urls import path

from . import subscriptions, views

app_name = "core"

urlpatterns = [
    path("subscriptions/", subscriptions.index, name="subscriptions"),
    path("subscriptions/setup/", subscriptions.initialize, name="subscription_setup"),
    path("subscriptions/plans/", subscriptions.plans, name="subscription_plans"),
    path("subscriptions/plans/new/", subscriptions.publish, name="subscription_publish"),
    path("subscriptions/<int:pk>/", subscriptions.manage, name="subscription_manage"),
    path("help/", views.help_center, name="help_center"),
]