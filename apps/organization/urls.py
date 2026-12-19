from django.urls import path
from . import views

app_name = "organization"
urlpatterns = [
    path("", views.index, name="index"),
    path("<int:business_id>/", views.overview, name="overview"),
]
