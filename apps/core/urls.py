from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("help/", views.help_center, name="help_center"),
]