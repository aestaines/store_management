from django.core.management import call_command
from django.test import TestCase

from apps.accounts.operational_access import RESOURCE_READ_CONTRACTS
from apps.core.action_registry import ACTION_CONTRACTS
from apps.core.models import RegisteredModule, ResourceCapability


class CapabilityStagingTests(TestCase):

    def setUp(self):
        self.legacy = set(RESOURCE_READ_CONTRACTS.values())

        self.granular = {
            (c.module, c.resource, c.action)
            for c in ACTION_CONTRACTS
        }

        self.contracts = self.legacy | self.granular

        for module, _, _ in self.contracts:
            RegisteredModule.objects.get_or_create(
                key=module,
                defaults={
                    "plugin": module.rpartition(".")[0],
                    "definition": {},
                },
            )

    def synchronize(self):
        call_command(
            "sync_operational_capabilities",
            apply=True,
            verbosity=0,
        )

    def capability(self, contract):
        module, resource, action = contract

        return ResourceCapability.objects.get(
            resource__module_id=module,
            resource__code=resource,
            action__code=action,
        )

    def test_legacy_capabilities_created_active(self):
        self.synchronize()

        for contract in self.legacy:
            with self.subTest(contract=contract):
                self.assertTrue(
                    self.capability(contract).is_active
                )

    def test_granular_capabilities_created_inactive(self):
        self.synchronize()

        for contract in self.granular - self.legacy:
            with self.subTest(contract=contract):
                self.assertFalse(
                    self.capability(contract).is_active
                )

    def test_repeat_sync_preserves_staged_status(self):
        self.synchronize()
        self.synchronize()

        for contract in self.granular - self.legacy:
            self.assertFalse(
                self.capability(contract).is_active
            )

    def test_existing_active_status_preserved(self):
        self.synchronize()

        contract = sorted(
            self.granular - self.legacy
        )[0]

        capability = self.capability(contract)

        ResourceCapability.objects.filter(
            pk=capability.pk
        ).update(is_active=True)

        self.synchronize()

        capability.refresh_from_db()

        self.assertTrue(capability.is_active)

    def test_existing_inactive_legacy_status_preserved(self):
        self.synchronize()

        contract = sorted(self.legacy)[0]
        capability = self.capability(contract)

        ResourceCapability.objects.filter(
            pk=capability.pk
        ).update(is_active=False)

        self.synchronize()

        capability.refresh_from_db()

        self.assertFalse(capability.is_active)

    def test_preview_does_not_create_capabilities(self):
        before = ResourceCapability.objects.count()

        call_command(
            "sync_operational_capabilities",
            verbosity=0,
        )

        self.assertEqual(
            ResourceCapability.objects.count(),
            before,
        )
