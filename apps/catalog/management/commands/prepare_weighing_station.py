"""Register only the reviewed weighing route and capability on an existing Products page."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.audit_logs import services as audit
from apps.core.action_registry import CATALOG
from apps.core.models import (AdministratorCapabilityGrant, CapabilityAction, ModuleResource,
                              PageRoute, RegisteredPage, ResourceCapability)
from apps.core.page_action_registry import page_for_action
from apps.core.page_registry import page_for_route
from apps.core.route_action_registry import action_for_route
from apps.organization.models import JobPositionCapability, PersonnelCapabilityOverride

PAGE = "catalog.products"
ROUTE = "catalog:weighing"


class Command(BaseCommand):
    help = "Register the weighing station on an active Products page without assigning permissions."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        page = RegisteredPage.objects.select_for_update().filter(
            pk=PAGE, module_id=CATALOG, is_active=True).first()
        if not page or not page.routes.filter(route_name="catalog:product_list", slug="").exists():
            raise CommandError("Prepare the active Products page first.")
        if PageRoute.objects.filter(route_name=ROUTE).exclude(page=page, slug="").exists():
            raise CommandError("Unexpected weighing route ownership.")
        key = f"{CATALOG}.weighing.print"
        if (page_for_route(ROUTE).key != PAGE or page_for_action(key) != PAGE
                or any(action_for_route(ROUTE, m).key != key for m in ("GET", "HEAD", "POST"))):
            raise CommandError("Review weighing permission mapping.")
        if not options["apply"]:
            self.stdout.write(f"Preview: ensure {ROUTE} and {key} are active. No grants assigned.")
            return
        resource, _ = ModuleResource.objects.get_or_create(
            module_id=CATALOG, code="weighing", defaults={"name": "Weighing Station"})
        action, _ = CapabilityAction.objects.get_or_create(code="print", defaults={"name": "Print"})
        if not resource.is_active or not action.is_active:
            raise CommandError("Review inactive resource or print action first.")
        cap, created = ResourceCapability.objects.select_for_update().get_or_create(
            resource=resource, action=action, defaults={"is_active": True})
        if not cap.is_active:
            if any(model.objects.filter(capability=cap).exists() for model in (
                    AdministratorCapabilityGrant, JobPositionCapability, PersonnelCapabilityOverride)):
                raise CommandError("Review retained weighing grants first.")
            cap.is_active = True
            cap.save(update_fields=["is_active", "updated_at"])
            created = True
        _, registered = PageRoute.objects.get_or_create(page=page, route_name=ROUTE, slug="")
        if registered or created:
            audit.record(audit.Action.CONFIG, "core", username="prepare_weighing_station", instance=cap,
                         new={"route": ROUTE, "active": True}, message="Registered weighing station")
        self.stdout.write("Weighing Station ready. No grants assigned.")
