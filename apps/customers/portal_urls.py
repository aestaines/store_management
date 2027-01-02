from django.urls import path
from . import portal_views as views
from . import discovery_views as discovery, branding, credit_applications as credit
from apps.commerce import buyer_views as commerce

app_name = "customer_portal"
urlpatterns = [
    path("", views.home, name="home"),
    path("apply/", views.apply, name="apply"),
    path("discover/", discovery.discover, name="discover"),
    path("business/<int:pk>/", discovery.catalog, name="catalog"),
    path("business/<int:pk>/product/<int:product_id>/", discovery.catalog_product, name="catalog_product"),
    path("business/<int:pk>/image/<int:listing_id>/", discovery.catalog_image, name="catalog_image"),
    path("business/<int:pk>/connect/", discovery.connect, name="connect"),
    path("business/<int:pk>/cart/", commerce.cart, name="cart"),
    path("business/<int:pk>/cart/change/", commerce.cart_change, name="cart_change"),
    path("business/<int:pk>/cart/submit/", commerce.order_submit, name="order_submit"),
    path("orders/", commerce.order_history, name="order_history"),
    path("notifications/", commerce.notifications, name="notifications"),
    path("notifications/read/", commerce.read_notifications, name="read_notifications"),
    path("notifications/<int:pk>/open/", commerce.open_notification, name="open_notification"),
    path("orders/<uuid:reference>/", commerce.order_detail, name="order_detail"),
    path("orders/<uuid:reference>/payment-proof/", commerce.order_payment_proof, name="order_payment_proof"),
    path("orders/<uuid:reference>/cancel/", commerce.order_cancel, name="order_cancel"),
    path("business/<int:pk>/branding/", branding.image, name="branding_image"),
    path("business/<int:pk>/credit/", credit.apply, name="credit_apply"),
    path("credit-applications/", credit.history, name="credit_history"),
    path("manage/branding/", branding.manage, name="branding"),
    path("manage/branding/preview/", branding.preview, name="branding_preview"),
    path("manage/credit/", credit.manage, name="credit_manage"),
    path("manage/credit/<int:pk>/", credit.review, name="credit_review"),
    path("manage/credit/<int:pk>/document/", credit.document, name="credit_document"),
    path("manage/", views.manage, name="manage"),
    path("manage/storefront/", discovery.manage, name="storefront"),
    path("manage/storefront/settings/", discovery.settings_update, name="storefront_settings"),
    path("manage/storefront/listings/", discovery.publish, name="storefront_publish"),
    path("manage/settings/", views.settings_update, name="settings"),
    path("manage/<int:pk>/", views.detail, name="detail"),
    path("manage/<int:pk>/review/", views.decide, name="decide"),
]
