from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from django.views.generic import TemplateView
from apps.core import acquisition, directory, views as core_views

urlpatterns = [
    path("", core_views.home, name="home"),
    path("applications/", directory.directory, name="applications"),
    path("applications/<slug:slug>/", directory.detail, name="application"),
    path("applications/<slug:slug>/request/", acquisition.register, name="application_request"),
    path("interest/received/", TemplateView.as_view(template_name="public/interest_received.html"), name="interest_received"),
    path("about-software/", TemplateView.as_view(template_name="public/software_about.html"), name="software_about"),
    path("features/", TemplateView.as_view(template_name="public/features.html"), name="features"),
    path("pricing/", acquisition.pricing, name="pricing"),
    path("register/", acquisition.register, name="register"),
    path("register/received/", TemplateView.as_view(template_name="public/received.html"), name="registration_received"),
    path("admin/", admin.site.urls),
    path("core/", include("apps.core.urls")),
    path("organization/", include("apps.organization.urls")),
    path("accounts/", include("apps.accounts.urls")),
    path("dashboard/", include("apps.dashboard.urls")),
    path("stores/", include("apps.stores.urls")),
    path("catalog/", include("apps.catalog.urls")),
    path("promotions/", include("apps.promotions.urls")),
    path("inventory/", include("apps.inventory.urls")),
    path("suppliers/", include("apps.suppliers.urls")),
    path("purchases/", include("apps.purchases.urls")),
    path("sales/", include("apps.sales.urls")),
    path("customers/", include("apps.customers.urls")),
    path("expenses/", include("apps.expenses.urls")),
    path("reports/", include("apps.reports.urls")),
    path("audit-logs/", include("apps.audit_logs.urls")),
    
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
