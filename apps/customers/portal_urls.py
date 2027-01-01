from django.urls import path
from . import portal_views as views

app_name = "customer_portal"
urlpatterns = [
    path("", views.home, name="home"),
    path("apply/", views.apply, name="apply"),
    path("manage/", views.manage, name="manage"),
    path("manage/settings/", views.settings_update, name="settings"),
    path("manage/<int:pk>/", views.detail, name="detail"),
    path("manage/<int:pk>/review/", views.decide, name="decide"),
]
