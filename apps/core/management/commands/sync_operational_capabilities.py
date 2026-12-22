from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.operational_access import RESOURCE_READ_CONTRACTS
from apps.core.models import RegisteredModule, ModuleResource, CapabilityAction, ResourceCapability


class Command(BaseCommand):
    help = "Register reviewed operational read capabilities; never assign personnel grants."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        apply = options["apply"]
        for code, (module_key, resource_code, action_code) in RESOURCE_READ_CONTRACTS.items():
            module = RegisteredModule.objects.filter(pk=module_key).first()
            if module is None:
                raise CommandError(f"Missing module {module_key}; synchronize module registry first.")
            self.stdout.write(f"{'Apply' if apply else 'Preview'} {module_key}.{resource_code}.{action_code} -> {code}")
            if apply:
                resource, _ = ModuleResource.objects.get_or_create(
                    module=module, code=resource_code,
                    defaults={"name": resource_code.replace("_", " ").title()},
                )
                action, _ = CapabilityAction.objects.get_or_create(
                    code=action_code, defaults={"name": action_code.replace("_", " ").title()},
                )
                ResourceCapability.objects.get_or_create(resource=resource, action=action)
        self.stdout.write("No personnel grants assigned.")
