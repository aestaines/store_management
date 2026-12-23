from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.urls import resolve, reverse

from apps.audit_logs.models import AuditLog
from apps.core.models import RegisteredModule, RegisteredPage, PageRoute
from apps.core.page_registry import BY_KEY
from apps.core.page_pilot_policy import PILOT_ROUTES


class Command(BaseCommand):
    help = "Preview or activate the reviewed Dashboard page. Never assigns grants."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        apply = options["apply"]
        definition = BY_KEY["dashboard.home"]
        modules = RegisteredModule.objects.all()
        pages = RegisteredPage.objects.all()
        routes = PageRoute.objects.all()
        if apply:
            modules = modules.select_for_update()
            pages = pages.select_for_update()
            routes = routes.select_for_update()
        module = modules.filter(pk=definition.module, available=True, enabled=True).first()
        page = pages.filter(pk=definition.key, module_id=definition.module).first()
        if module is None or page is None:
            raise CommandError("Synchronize and enable the Dashboard module and page registry first.")
        expected = {(route, definition.slug or "") for route in definition.routes}
        actual = set(routes.filter(page_id=page.pk).values_list("route_name", "slug"))
        if actual != expected or set(definition.routes) != PILOT_ROUTES:
            raise CommandError("Dashboard routes differ from the reviewed pilot.")
        from apps.dashboard.dispatch import index
        if resolve(reverse("dashboard:index")).func is not index:
            raise CommandError("Dashboard dispatcher is not installed.")
        if page.is_active:
            self.stdout.write("Dashboard page already active. No grants assigned.")
            return
        if apply:
            page.is_active = True
            page.save(update_fields=["is_active", "updated_at"])
            AuditLog.objects.create(
                action=AuditLog.Action.CONFIG, module="core",
                record_type="RegisteredPage", record_id=page.pk,
                record_repr=page.label,
                old_values={"is_active": False}, new_values={"is_active": True},
                message="Dashboard page activated by activate_page_pilot management command.",
            )
        self.stdout.write(("Activated" if apply else "Would activate") + " dashboard.home. No grants assigned.")
