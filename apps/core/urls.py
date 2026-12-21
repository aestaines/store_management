from django.urls import path

from . import module_admin, collaboration, acquisition, directory, notices, billing, subscriptions, views

app_name = "core"

urlpatterns = [
    path("modules/", module_admin.index, name="modules"),
    path("modules/refresh/", module_admin.refresh, name="module_refresh"),
    path("modules/<str:key>/configure/", module_admin.configure, name="module_configure"),
    path("chat/files/<int:pk>/", collaboration.chat_file, name="chat_file"),
    path("messages/", collaboration.workspace, name="communications"),
    path("messages/<int:business_id>/<slug:folder>/", collaboration.workspace, name="messages"),
    path("subscriptions/applications/", directory.manage, name="applications"),
    path("subscriptions/applications/new/", directory.edit, name="application_new"),
    path("subscriptions/applications/<int:pk>/", directory.edit, name="application_edit"),
    path("notifications/<int:pk>/read/", notices.mark_notice, {"state": "read"}, name="notice_read"),
    path("notifications/<int:pk>/unread/", notices.mark_notice, {"state": "unread"}, name="notice_unread"),
    path("notifications/", notices.notifications, name="notifications"),
    path("notifications/<int:pk>/", notices.open_notice, name="open_notice"),
    path("subscriptions/plans/<int:pk>/visibility/", acquisition.visibility, name="visibility"),
    path("subscriptions/requests/", acquisition.requests, name="requests"),
    path("subscriptions/requests/<int:pk>/", acquisition.update_request, name="update_request"),
    path("my-subscription/", billing.dashboard, name="my_subscription"),
    path("subscriptions/billing/", billing.dashboard, name="subscription_billing"),
    path("subscriptions/<int:pk>/issue/", billing.issue, name="subscription_issue"),
    path("statements/<int:pk>/", billing.statement, name="statement"),
    path("subscriptions/attachments/<int:pk>/", billing.payment_attachment, name="payment_attachment"),
    path("statement-proofs/<int:pk>/", billing.proof, name="statement_proof"),
    path("subscriptions/", subscriptions.index, name="subscriptions"),
    path("subscriptions/setup/", subscriptions.initialize, name="subscription_setup"),
    path("subscriptions/plans/", subscriptions.plans, name="subscription_plans"),
    path("subscriptions/plans/<int:pk>/presentation/", subscriptions.presentation, name="subscription_presentation"),
    path("subscriptions/plans/<int:pk>/edit/", subscriptions.publish, name="subscription_edit"),
    path("subscriptions/plans/<int:pk>/delete/", subscriptions.delete_plan, name="subscription_delete"),
    path("subscriptions/plans/new/", subscriptions.publish, name="subscription_publish"),
    path("subscriptions/<int:pk>/", subscriptions.manage, name="subscription_manage"),
    path("help/", views.help_center, name="help_center"),
]