from django.urls import path
from . import views

app_name = "commerce"
urlpatterns = [
    path("", views.queue, name="queue"),
    path("configure/", views.configure, name="configure"),
    path("<uuid:reference>/", views.detail, name="detail"),
    path("<uuid:reference>/review/", views.review, name="review"),
]
