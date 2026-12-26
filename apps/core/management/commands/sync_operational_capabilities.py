from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.operational_access import RESOURCE_READ_CONTRACTS
from apps.core.action_registry import ACTION_CONTRACTS
from apps.core.models import (
    RegisteredModule,
    ModuleResource,
    CapabilityAction,
    ResourceCapability,
)


def capability_contracts():
    """Combine existing and granular contracts without duplicates."""
    legacy = set(RESOURCE_READ_CONTRACTS.values())

    granular = {
        (contract.module, contract.resource, contract.action)
        for contract in ACTION_CONTRACTS
    }

    return tuple(sorted(legacy | granular))


class Command(BaseCommand):
    help = (
        "Synchronize reviewed ERP resource capabilities "
        "without assigning personnel grants."
    )

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        apply = options["apply"]
        contracts = capability_contracts()

        module_keys = {
            module_key
            for module_key, _, _ in contracts
        }

        modules = RegisteredModule.objects.in_bulk(module_keys)

        missing = module_keys - set(modules)

        if missing:
            raise CommandError(
                "Missing registered modules: "
                + ", ".join(sorted(missing))
                + ". Synchronize module registry first."
            )

        created_count = 0
        existing_count = 0
        pending_count = 0

        for module_key, resource_code, action_code in contracts:
            key = f"{module_key}.{resource_code}.{action_code}"

            existing = ResourceCapability.objects.filter(
                resource__module_id=module_key,
                resource__code=resource_code,
                action__code=action_code,
            ).exists()

            if existing:
                existing_count += 1
                self.stdout.write(f"Existing {key}")
                continue

            if not apply:
                pending_count += 1
                self.stdout.write(f"Preview create {key}")
                continue

            resource, _ = ModuleResource.objects.get_or_create(
                module=modules[module_key],
                code=resource_code,
                defaults={
                    "name": resource_code.replace("_", " ").title()
                },
            )

            action, _ = CapabilityAction.objects.get_or_create(
                code=action_code,
                defaults={
                    "name": action_code.replace("_", " ").title()
                },
            )

            _, created = ResourceCapability.objects.get_or_create(
                resource=resource,
                action=action,
                defaults={
                    "is_active": (
                        module_key,
                        resource_code,
                        action_code,
                    ) in set(RESOURCE_READ_CONTRACTS.values()),
                },
            )

            if created:
                created_count += 1
                self.stdout.write(f"Created {key}")
            else:
                existing_count += 1
                self.stdout.write(f"Existing {key}")

        self.stdout.write("")
        self.stdout.write(f"Total contracts: {len(contracts)}")
        self.stdout.write(f"Existing capabilities: {existing_count}")
        self.stdout.write(f"Pending capabilities: {pending_count}")
        self.stdout.write(f"Created capabilities: {created_count}")
        self.stdout.write("No personnel grants assigned.")

        if not apply:
            self.stdout.write(
                "Preview only. Use --apply to synchronize."
            )
