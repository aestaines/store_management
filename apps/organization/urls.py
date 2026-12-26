from functools import wraps

from django.core.exceptions import PermissionDenied
from django.conf import settings
from django.urls import path
from apps.stores.business_workspace_session import selected_business_id
from . import capability_views, page_editor_views, personnel_action_views, personnel_page_views, role_planner, views

app_name = "organization"


def business_path(route, view, *, name):
    """Check the workspace before dispatching any business-specific editor or list."""
    @wraps(view)
    def scoped(request, *args, **kwargs):
        selected = selected_business_id(request)
        if selected is not None and kwargs["business_id"] != selected:
            raise PermissionDenied
        if settings.ERP_UNIFIED_PERMISSIONS_ENABLED and name in {
            "position_pages", "position_capabilities", "personnel_pages", "personnel_actions",
        }:
            from .unified_permissions import editor
            return editor(request, *args, **kwargs)
        return view(request, *args, **kwargs)

    return path(route, scoped, name=name)


urlpatterns = [
    business_path("<int:business_id>/personnel/<int:membership_id>/actions/", personnel_action_views.editor, name="personnel_actions"),
    business_path("<int:business_id>/personnel/<int:membership_id>/pages/", personnel_page_views.editor, name="personnel_pages"),
    business_path("<int:business_id>/positions/<int:position_id>/pages/", page_editor_views.editor, name="position_pages"),
    business_path("<int:business_id>/positions/<int:position_id>/capabilities/", capability_views.editor, name="position_capabilities"),
    business_path("<int:business_id>/positions/<int:position_id>/roles/", role_planner.planner, name="position_roles"),
    business_path("<int:business_id>/positions/<int:position_id>/assign/", views.bulk_position, name="bulk_position"),
    business_path("<int:business_id>/positions/<int:position_id>/personnel/", views.position_personnel, name="position_personnel"),
    business_path("<int:business_id>/personnel/<int:membership_id>/supervisor-options/", views.supervisor_options, name="supervisor_options"),
    business_path("<int:business_id>/personnel/<int:membership_id>/reporting/", views.reporting, name="reporting"),
    business_path("<int:business_id>/personnel/", views.personnel, name="personnel"),
    business_path("<int:business_id>/personnel/<int:membership_id>/", views.appointment, name="appointment"),
    business_path("<int:business_id>/<str:tab>/new/", views.metadata_form, name="metadata_create"),
    business_path("<int:business_id>/<str:tab>/<int:object_id>/edit/", views.metadata_form, name="metadata_edit"),
    business_path("<int:business_id>/<str:tab>/<int:object_id>/status/", views.metadata_status, name="metadata_status"),
    path("", views.index, name="index"),
    business_path("<int:business_id>/", views.overview, name="overview"),
]
