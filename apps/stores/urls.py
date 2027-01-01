from django.urls import path

from . import views, business_choices, workspace, business_workspace_entry
from apps.core import administrator_page_views

app_name = "stores"


def regulatory_route(view):
    from functools import wraps
    from django.core.exceptions import PermissionDenied
    from django.shortcuts import redirect
    from apps.core.store_sales import enabled

    @wraps(view)
    def guarded(request, *args, **kwargs):
        if not enabled():
            return view(request, *args, **kwargs)
        if request.method == "GET" and view == views.regulatory_approval_list:
            return redirect("sales:approvals")
        raise PermissionDenied
    return guarded

urlpatterns = [
    path("business-entities/<int:business_id>/administrators/<int:membership_id>/pages/", administrator_page_views.editor, name="administrator_pages"),
    path("workspace/store/", business_workspace_entry.store_management, name="store_management"),
    path("workspace/business/", business_workspace_entry.home, name="business_workspace_home"),
    path("workspace/business/choose/", business_workspace_entry.choose, name="business_workspace_choose"),
    path("workspace/business/select/", business_workspace_entry.select, name="business_workspace_select"),
    path("workspace/search/", workspace.search, name="workspace_search"),
    path("workspace/", workspace.switch, name="workspace_switch"),
    path("business-options/", business_choices.options, name="business_options"),
    path("business-entities/<int:pk>/owner-user-options/", views.owner_user_options, name="owner_user_options"),
    path("business-entities/<int:pk>/administrators/user-options/", views.administrator_user_options, name="administrator_user_options"),
    path("business-entities/<int:pk>/administrators/<int:membership_pk>/permissions/", views.business_administrator_permissions, name="business_administrator_permissions"),
    path("business-entities/<int:pk>/administrators/add/", views.business_administrator_add, name="business_administrator_add"),
    path("business-entities/<int:pk>/administrators/<int:membership_pk>/remove/", views.business_administrator_remove, name="business_administrator_remove"),
    path("business-entities/<int:pk>/administrators/<int:membership_pk>/purge/", views.business_administrator_purge, name="business_administrator_purge"),
    path("business-administrators/", views.business_administrator_index, name="business_administrator_index"),
    path("settings/", views.settings_view, name="settings"),
    path("registration-documents/<int:pk>/view/", views.registration_document_view, name="registration_document_view"),
    path("api/regulatory-approvals/terminals/", regulatory_route(views.regulatory_approval_terminal_options), name="api_regulatory_approval_terminal_options"),
    path("regulatory-approvals/", regulatory_route(views.regulatory_approval_list), name="regulatory_approval_list"),
    path("regulatory-approvals/new/", regulatory_route(views.regulatory_approval_create), name="regulatory_approval_create"),
    path("regulatory-approvals/<int:pk>/edit/", regulatory_route(views.regulatory_approval_edit), name="regulatory_approval_edit"),
    path("regulatory-approvals/<int:pk>/action/<str:action>/", regulatory_route(views.regulatory_approval_action), name="regulatory_approval_action"),
    path("business-entities/<int:pk>/assign-owner/", views.business_entity_assign_owner, name="business_entity_assign_owner"),
    path("business-entities/<int:pk>/administrators/", views.business_administrators, name="business_administrators"),
    path("business-entities/new/", views.business_entity_create, name="business_entity_create"),
    path("business-entities/<int:pk>/edit/", views.business_entity_edit, name="business_entity_edit"),
    path("business-entities/<int:pk>/verify/", views.business_entity_verify, name="business_entity_verify"),
    path("new/", views.store_create, name="store_create"),
    path("<int:pk>/edit/", views.store_edit, name="store_edit"),
    path("<int:pk>/verify-registration/", views.store_verify, name="store_verify"),
    path("printers/new/", views.printer_setup, name="printer_create"),
    path("printers/<int:pk>/edit/", views.printer_setup, name="printer_edit"),
    path("terminals/new/", views.pos_terminal_create, name="pos_terminal_create"),
    path("terminals/<int:pk>/edit/", views.pos_terminal_edit, name="pos_terminal_edit"),
    path("warehouses/new/", views.warehouse_create, name="warehouse_create"),
    path("warehouses/<int:pk>/edit/", views.warehouse_edit, name="warehouse_edit"),
    path("warehouses/<int:pk>/toggle/", views.warehouse_toggle, name="warehouse_toggle"),
]
