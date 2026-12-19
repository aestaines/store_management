from django.urls import path

from . import views
from .role_views import role_workspace

app_name = "core"

urlpatterns = [
    path("business/<int:business_id>/roles/", role_workspace, name="roles"),
    path("business/<int:business_id>/roles/<int:role_id>/", role_workspace, name="role_edit"),
    path("business/<int:business_id>/recommend/<int:position_id>/", role_workspace, name="role_recommend"),
    path("help/", views.help_center, name="help_center"),
]
