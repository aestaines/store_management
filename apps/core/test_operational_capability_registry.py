from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from apps.accounts.operational_access import RESOURCE_READ_CONTRACTS
from apps.core.management.commands.sync_operational_capabilities import capability_contracts
from apps.core.models import RegisteredModule, ResourceCapability
from apps.organization.models import JobPositionCapability


class OperationalCapabilityRegistryTests(TestCase):
    def setUp(self):
        for module, _, _ in capability_contracts():
            RegisteredModule.objects.get_or_create(
                key=module, defaults={"plugin": module.rpartition(".")[0], "definition": {}},
            )

    def test_preview_and_repeatable_apply(self):
        before = ResourceCapability.objects.count()
        grants = JobPositionCapability.objects.count()
        call_command("sync_operational_capabilities", stdout=StringIO())
        self.assertEqual(ResourceCapability.objects.count(), before)
        for _ in range(2):
            call_command("sync_operational_capabilities", apply=True, stdout=StringIO())
        for module, resource, action in RESOURCE_READ_CONTRACTS.values():
            self.assertEqual(ResourceCapability.objects.filter(
                resource__module_id=module, resource__code=resource, action__code=action,
            ).count(), 1)
        self.assertEqual(JobPositionCapability.objects.count(), grants)

    def test_missing_module_rolls_back_registration(self):
        module = list(RESOURCE_READ_CONTRACTS.values())[-1][0]
        RegisteredModule.objects.filter(pk=module).delete()
        before = ResourceCapability.objects.count()
        with self.assertRaises(CommandError):
            call_command("sync_operational_capabilities", apply=True, stdout=StringIO())
        self.assertEqual(ResourceCapability.objects.count(), before)
