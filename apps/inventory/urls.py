from functools import wraps

from django.core.exceptions import PermissionDenied
from django.urls import path

from apps.core.store_inventory import enabled

from . import views

app_name = "inventory"

def legacy_only(view):
    @wraps(view)
    def dispatch(request, *args, **kwargs):
        if enabled():
            raise PermissionDenied("This inventory operation is not enabled for the workspace.")
        return view(request, *args, **kwargs)
    return dispatch


urlpatterns = [
    path("", views.overview, name="overview"),
    path("movements/", views.movement_list, name="movement_list"),
    path("adjust/", views.adjust, name="adjust"),
    path("transfers/", views.transfer_list, name="transfer_list"),
    path("transfers/new/", legacy_only(views.transfer_create), name="transfer_create"),
    path("transfers/<int:pk>/", legacy_only(views.transfer_detail), name="transfer_detail"),
    path("counts/", views.count_list, name="count_list"),
    path("counts/new/", legacy_only(views.count_create), name="count_create"),
    path("counts/<int:pk>/", legacy_only(views.count_detail), name="count_detail"),
    path("expiry/", views.expiry, name="expiry"),
    path("expiry/export/", views.expiry_export, name="expiry_export"),
]
