
from django.urls import path

from . import views

app_name = "promotions"

urlpatterns = [
    path("", views.promotion_list, name="list"),
    path("report/", views.promotion_report, name="report"),
    path("report/export/csv/", views.promotion_report_csv, name="report_csv"),
    path(
        "report/export/excel/",
        views.promotion_report_excel,
        name="report_excel",
    ),
    path(
        "report/export/pdf/",
        views.promotion_report_pdf,
        name="report_pdf",
    ),
    path("new/", views.promotion_create, name="create"),
    path("<int:pk>/", views.promotion_detail, name="detail"),
    path("<int:pk>/edit/", views.promotion_edit, name="edit"),
    path("<int:pk>/delete/", views.promotion_delete, name="delete"),
    path(
        "<int:pk>/toggle-status/",
        views.promotion_toggle_status,
        name="toggle_status",
    ),
]
