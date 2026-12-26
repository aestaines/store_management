from django.urls import path
from . import capability_views, page_editor_views, personnel_action_views, personnel_page_views, role_planner, views

app_name = "organization"
urlpatterns = [
    path("<int:business_id>/personnel/<int:membership_id>/actions/", personnel_action_views.editor, name="personnel_actions"),
    path("<int:business_id>/personnel/<int:membership_id>/pages/", personnel_page_views.editor, name="personnel_pages"),
    path("<int:business_id>/positions/<int:position_id>/pages/", page_editor_views.editor, name="position_pages"),
    path("<int:business_id>/positions/<int:position_id>/capabilities/", capability_views.editor, name="position_capabilities"),
    path("<int:business_id>/positions/<int:position_id>/roles/", role_planner.planner, name="position_roles"),
    path("<int:business_id>/positions/<int:position_id>/assign/", views.bulk_position, name="bulk_position"),
    path("<int:business_id>/positions/<int:position_id>/personnel/", views.position_personnel, name="position_personnel"),
    path("<int:business_id>/personnel/<int:membership_id>/supervisor-options/", views.supervisor_options, name="supervisor_options"),
    path("<int:business_id>/personnel/<int:membership_id>/reporting/", views.reporting, name="reporting"),
    path("<int:business_id>/personnel/", views.personnel, name="personnel"),
    path("<int:business_id>/personnel/<int:membership_id>/", views.appointment, name="appointment"),
    path("<int:business_id>/<str:tab>/new/", views.metadata_form, name="metadata_create"),
    path("<int:business_id>/<str:tab>/<int:object_id>/edit/", views.metadata_form, name="metadata_edit"),
    path("<int:business_id>/<str:tab>/<int:object_id>/status/", views.metadata_status, name="metadata_status"),
    path("", views.index, name="index"),
    path("<int:business_id>/", views.overview, name="overview"),
]
