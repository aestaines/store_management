from unittest.mock import patch

from django.test import TestCase

from apps.core.action_authorization import resolve_action_access
from apps.organization import test_personnel_capability_integration as fixtures
from apps.organization.models import PersonnelCapabilityOverride


class RuntimeCapabilitySubscriptionTests(TestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.PersonnelCapabilityIntegrationTests.setUp(self)

        from apps.stores.models import Warehouse
        from apps.core.entitlements import module_status

        self.warehouse = Warehouse.objects.create(
            store=self.branch,
            code="RUNTIME-WH",
            name="Runtime Inventory Warehouse",
            is_default=True,
            is_active=True,
        )

        status = module_status(
            business_id=self.business.pk,
            key=self.MODULE,
            branch_id=self.branch.pk,
            operator_id=self.staff.pk,
        )

        self.assertTrue(
            status.entitled,
            f"Subscription not entitled: {status.reason}",
        )

        self.assertTrue(
            status.ready,
            f"Missing operational requirements: {status.missing}",
        )

    def resolve_runtime(self):
        from apps.core.entitlements import module_status

        with patch(
            "apps.core.action_authorization.module_status",
            side_effect=module_status,
        ):
            return resolve_action_access(
                actor=self.staff,
                business_id=self.business.pk,
                branch_id=self.branch.pk,
                module_key=self.MODULE,
                resource_code="stock",
                action_code="view",
            )

    def override(self, decision):
        return PersonnelCapabilityOverride.objects.create(
            membership=self.member,
            capability_id=self.capability_id,
            decision=decision,
        )

    def test_active_subscription_preserves_position_grant(self):
        self.assertTrue(self.resolve_runtime().granted)

    def test_active_subscription_respects_individual_deny(self):
        self.override("deny")

        decision = self.resolve_runtime()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "individual_action_deny",
        )

    def test_paused_subscription_blocks_individual_allow(self):
        self.override("allow")

        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assertFalse(self.resolve_runtime().granted)

    def test_suspended_module_blocks_individual_allow(self):
        self.override("allow")

        self.subscription.suspended_modules.add(self.MODULE)

        self.assertFalse(self.resolve_runtime().granted)

    def test_removed_module_blocks_individual_allow(self):
        self.override("allow")

        self.plan.modules.remove(self.MODULE)

        self.assertFalse(self.resolve_runtime().granted)

    def test_inactive_plan_blocks_individual_allow(self):
        self.override("allow")

        self.plan.is_active = False
        self.plan.save(update_fields=["is_active"])

        self.assertFalse(self.resolve_runtime().granted)

    def test_restored_subscription_restores_eligible_access(self):
        self.override("allow")

        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assertFalse(self.resolve_runtime().granted)

        self.subscription.is_active = True
        self.subscription.save(update_fields=["is_active"])

        self.assertTrue(self.resolve_runtime().granted)

    def test_restored_subscription_preserves_individual_deny(self):
        self.override("deny")

        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assertFalse(self.resolve_runtime().granted)

        self.subscription.is_active = True
        self.subscription.save(update_fields=["is_active"])

        decision = self.resolve_runtime()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "individual_action_deny",
        )
