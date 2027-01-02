from django.urls import path
from . import views, fulfillment_views

app_name = "commerce"
urlpatterns = [
    path("", views.queue, name="queue"),
    path("preparation/", fulfillment_views.queue, name="preparation"),
    path("preparation/<uuid:reference>/", fulfillment_views.prepare, name="prepare"),
    path("delivery/", fulfillment_views.delivery, name="delivery"),
    path("delivery/<uuid:reference>/manage/", fulfillment_views.manage, name="delivery_manage"),
    path("delivery/<uuid:reference>/handover/", fulfillment_views.deliver, name="delivery_handover"),
    path("configure/", views.configure, name="configure"),
    path("<uuid:reference>/", views.detail, name="detail"),
    path("<uuid:reference>/review/", views.review, name="review"),
]
