from django.urls import path
from . import views

app_name = "organization"
urlpatterns = [
    path("<int:business_id>/<str:tab>/new/", views.metadata_form, name="metadata_create"),
    path("<int:business_id>/<str:tab>/<int:object_id>/edit/", views.metadata_form, name="metadata_edit"),
    path("<int:business_id>/<str:tab>/<int:object_id>/status/", views.metadata_status, name="metadata_status"),
    path("", views.index, name="index"),
    path("<int:business_id>/", views.overview, name="overview"),
]
