from django.urls import path

from . import dispatch

app_name = "dashboard"

urlpatterns = [path("", dispatch.index, name="index")]
