from django.urls import path
from . import portal_views as views
from . import discovery_views as discovery

app_name = "customer_portal"
urlpatterns = [
    path("", views.home, name="home"),
    path("apply/", views.apply, name="apply"),
    path("discover/", discovery.discover, name="discover"),
    path("business/<int:pk>/", discovery.catalog, name="catalog"),
    path("business/<int:pk>/image/<int:listing_id>/", discovery.catalog_image, name="catalog_image"),
    path("business/<int:pk>/connect/", discovery.connect, name="connect"),
    path("manage/", views.manage, name="manage"),
    path("manage/storefront/", discovery.manage, name="storefront"),
    path("manage/storefront/settings/", discovery.settings_update, name="storefront_settings"),
    path("manage/storefront/listings/", discovery.publish, name="storefront_publish"),
    path("manage/settings/", views.settings_update, name="settings"),
    path("manage/<int:pk>/", views.detail, name="detail"),
    path("manage/<int:pk>/review/", views.decide, name="decide"),
]
