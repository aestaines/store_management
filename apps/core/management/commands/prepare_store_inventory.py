"""Enable only the reviewed inventory definitions for local UI testing."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.audit_logs import services as audit
from apps.core.action_registry import INVENTORY
from apps.core.store_inventory import ADJUSTMENT_ACTIONS, TRANSFER_ACTIONS, adjustment_contract, transfer_contract
from apps.core.models import (
    AdministratorCapabilityGrant, AdministratorPageGrant, RegisteredModule,
    RegisteredPage, ResourceCapability,
)
from apps.core.store_inventory import COUNT_ACTIONS, ROUTES, count_contracts, enabled, operation
from apps.organization.models import (
    JobPositionCapability, JobPositionPageAccess, PersonnelCapabilityOverride, PersonnelPageOverride,
)


class Command(BaseCommand):
    help = "Preview inventory pages and actions. --apply activates global definitions without assigning grants."

    module_key = INVENTORY
    area = "inventory"
    feature_enabled = staticmethod(enabled)

    def definitions(self):
        pages, actions = {}, {}
        for route in sorted(ROUTES):
            definition, contracts = operation(route, "GET")
            pages[definition.key] = definition
            for contract in contracts:
                actions[contract.key] = contract
        for action in ADJUSTMENT_ACTIONS:
            contract = adjustment_contract(action)
            actions[contract.key] = contract
        for action in TRANSFER_ACTIONS:
            contract = transfer_contract(action)
            actions[contract.key] = contract
        for action in COUNT_ACTIONS:
            for contract in count_contracts(action):
                actions[contract.key] = contract
        return pages, actions

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **opts):
        apply = opts["apply"]
        self.stdout.write(f"Database: {connection.settings_dict['NAME']}")
        if apply and not (
            settings.DEBUG and settings.APP_ENV in {"development", "test"} and self.feature_enabled()
            and connection.vendor == "mysql"
            and str(connection.settings_dict.get("HOST") or "").strip().lower() in {"", "127.0.0.1", "localhost", "::1"}
        ):
            raise CommandError(f"Enable the {self.area} workspace in local development/test MySQL with DEBUG enabled.")
        modules = RegisteredModule.objects.filter(pk=self.module_key, available=True, enabled=True)
        if not (modules.select_for_update() if apply else modules).exists():
            raise CommandError(f"{self.area.title()} must be registered and enabled.")
        pages, actions = self.definitions()
        pending = []
        for key, definition in sorted(pages.items()):
            rows = RegisteredPage.objects.filter(pk=key, module_id=self.module_key)
            page = (rows.select_for_update() if apply else rows).first()
            if not page or set(page.routes.values_list("route_name", "slug")) != {(r, definition.slug or "") for r in definition.routes}:
                raise CommandError(f"Synchronize page registry before activation: {key}")
            if not page.is_active:
                if (AdministratorPageGrant.objects.filter(page=page).exists()
                        or JobPositionPageAccess.objects.filter(page=page).exists()
                        or PersonnelPageOverride.objects.filter(page=page).exists()):
                    raise CommandError(f"Review retained page grants before activation: {key}")
                pending.append((key, page))
        for key, contract in sorted(actions.items()):
            rows = ResourceCapability.objects.filter(
                resource__module_id=self.module_key, resource__code=contract.resource, action__code=contract.action,
                resource__is_active=True, action__is_active=True,
            )
            cap = (rows.select_for_update() if apply else rows).first()
            if not cap:
                raise CommandError(f"Missing capability or disabled parent: {key}. Check sync_operational_capabilities.")
            if not cap.is_active:
                if (AdministratorCapabilityGrant.objects.filter(capability=cap).exists()
                        or JobPositionCapability.objects.filter(capability=cap).exists()
                        or PersonnelCapabilityOverride.objects.filter(capability=cap).exists()):
                    raise CommandError(f"Review retained action grants before activation: {key}")
                pending.append((key, cap))
        for key, item in pending:
            self.stdout.write(("Activate " if apply else "Would activate ") + key)
            if apply:
                item.is_active = True
                item.save(update_fields=["is_active", "updated_at"])
                audit.record(audit.Action.CONFIG, "core", username=f"local_{self.area}_setup", instance=item,
                             old={"is_active": False}, new={"is_active": True, "key": key},
                             message=f"Activate reviewed {self.area} definition.")
        self.stdout.write(f"{len(pages)} pages, {len(actions)} actions, {len(pending)} changes. No grants assigned.")
