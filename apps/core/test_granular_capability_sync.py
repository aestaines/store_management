from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from apps.accounts.operational_access import RESOURCE_READ_CONTRACTS
from apps.core.action_registry import ACTION_CONTRACTS
from apps.core.management.commands.sync_operational_capabilities import (
    capability_contracts,
)
from apps.core.models import (
    RegisteredModule,
    ModuleResource,
    CapabilityAction,
    ResourceCapability,
)
from apps.organization.models import JobPositionCapability


class GranularCapabilitySyncTests(TestCase):

    def setUp(self):
        for module, _, _ in capability_contracts():
            RegisteredModule.objects.get_or_create(
                key=module,
                defaults={
                    "plugin": module.rpartition(".")[0],
                    "definition": {},
                },
            )

    def synchronize(self, *, apply=False):
        output = StringIO()

        call_command(
            "sync_operational_capabilities",
            apply=apply,
            stdout=output,
        )

        return output.getvalue()

    def database_counts(self):
        return (
            ModuleResource.objects.count(),
            CapabilityAction.objects.count(),
            ResourceCapability.objects.count(),
            JobPositionCapability.objects.count(),
        )

    def test_unique_contract_count(self):
        contracts = capability_contracts()

        expected = set(RESOURCE_READ_CONTRACTS.values()) | {
            (c.module, c.resource, c.action) for c in ACTION_CONTRACTS
        }
        self.assertEqual(set(contracts), expected)
        self.assertEqual(len(contracts), len(set(contracts)))

    def test_all_granular_contracts_preserved(self):
        contracts = set(capability_contracts())

        for contract in ACTION_CONTRACTS:
            self.assertIn(
                (contract.module, contract.resource, contract.action),
                contracts,
            )

    def test_all_legacy_contracts_preserved(self):
        self.assertTrue(
            set(RESOURCE_READ_CONTRACTS.values())
            <= set(capability_contracts())
        )

    def test_preview_does_not_write(self):
        before = self.database_counts()

        output = self.synchronize()

        self.assertEqual(self.database_counts(), before)
        self.assertIn("Preview only", output)

    def test_apply_registers_every_contract(self):
        self.synchronize(apply=True)

        for module, resource, action in capability_contracts():
            self.assertEqual(
                ResourceCapability.objects.filter(
                    resource__module_id=module,
                    resource__code=resource,
                    action__code=action,
                ).count(),
                1,
            )

    def test_repeatable_apply_preserves_counts(self):
        self.synchronize(apply=True)
        before = self.database_counts()

        output = self.synchronize(apply=True)

        self.assertEqual(self.database_counts(), before)
        self.assertIn("Created capabilities: 0", output)

    def test_existing_capability_identity_preserved(self):
        self.synchronize(apply=True)

        capability = ResourceCapability.objects.get(
            resource__module_id="aes.retail.catalog",
            resource__code="products",
            action__code="view",
        )

        original_id = capability.pk

        self.synchronize(apply=True)

        capability.refresh_from_db()
        self.assertEqual(capability.pk, original_id)

    def test_inactive_capability_not_reactivated(self):
        self.synchronize(apply=True)

        capability = ResourceCapability.objects.get(
            resource__module_id="aes.retail.catalog",
            resource__code="products",
            action__code="view",
        )

        capability.is_active = False
        capability.save()

        self.synchronize(apply=True)

        capability.refresh_from_db()
        self.assertFalse(capability.is_active)

    def test_existing_resource_name_preserved(self):
        self.synchronize(apply=True)

        resource = ModuleResource.objects.get(
            module_id="aes.retail.catalog",
            code="products",
        )

        resource.name = "Custom Product Resource"
        resource.save()

        self.synchronize(apply=True)

        resource.refresh_from_db()
        self.assertEqual(
            resource.name,
            "Custom Product Resource",
        )

    def test_no_automatic_job_position_grants(self):
        before = JobPositionCapability.objects.count()

        self.synchronize(apply=True)

        self.assertEqual(
            JobPositionCapability.objects.count(),
            before,
        )

    def test_missing_module_rejects_apply(self):
        RegisteredModule.objects.filter(
            pk="aes.retail.inventory"
        ).delete()

        before = self.database_counts()

        with self.assertRaises(CommandError):
            self.synchronize(apply=True)

        self.assertEqual(self.database_counts(), before)

    def test_missing_module_rejects_preview(self):
        RegisteredModule.objects.filter(
            pk="aes.retail.catalog"
        ).delete()

        before = self.database_counts()

        with self.assertRaises(CommandError):
            self.synchronize()

        self.assertEqual(self.database_counts(), before)

    def test_preview_after_apply_has_no_pending_contracts(self):
        self.synchronize(apply=True)

        output = self.synchronize()

        self.assertIn("Pending capabilities: 0", output)
        self.assertIn("Created capabilities: 0", output)
