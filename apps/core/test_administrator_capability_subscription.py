from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import (
    BusinessEntityMembership,
    UserStoreAssignment,
)
from apps.core import test_runtime_capability_subscription as fixtures
from apps.core.action_authorization import resolve_action_access
from apps.core.administrator_capability_access import (
    editable_administrator_capabilities,
    replace_administrator_capabilities,
    revoke_administrator_capabilities,
)
from apps.core.entitlements import (
    deployment_catalog,
    module_status,
    required_modules,
)


class AdministratorCapabilitySubscriptionTests(TestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.RuntimeCapabilitySubscriptionTests.setUp(self)

        self.admin.store = self.branch
        self.admin.save(update_fields=["store"])

        UserStoreAssignment.objects.get_or_create(
            user=self.admin,
            store=self.branch,
            defaults={"is_active": True},
        )

        self.admin_membership, _ = (
            BusinessEntityMembership.objects.update_or_create(
                business_entity=self.business,
                user=self.admin,
                defaults={
                    "role": BusinessEntityMembership.Role.ADMINISTRATOR,
                    "is_active": True,
                },
            )
        )

        self.view_key = f"{self.MODULE}.stock.view"
        self.adjust_key = f"{self.MODULE}.stock.adjust"

        policy_patch = patch(
            "apps.core.action_security_policy.DELEGABLE_ACTIONS",
            frozenset({
                self.view_key,
                self.adjust_key,
            }),
        )
        policy_patch.start()
        self.addCleanup(policy_patch.stop)

        status = module_status(
            business_id=self.business.pk,
            key=self.MODULE,
            branch_id=self.branch.pk,
            operator_id=self.admin.pk,
        )

        self.assertTrue(
            status.ready,
            f"Administrator setup incomplete: {status}",
        )

    def selected(self):
        return set(
            self.admin_membership.capability_grants.values_list(
                "capability_id",
                flat=True,
            )
        )

    def editable(self):
        return editable_administrator_capabilities(
            self.business.pk,
        )

    def replace(self, requested, **kwargs):
        editable = self.editable()

        values = {
            "actor": self.owner,
            "business_id": self.business.pk,
            "membership_id": self.admin_membership.pk,
            "capability_ids": requested,
            "expected_selected": self.selected() & editable,
            "expected_editable": editable,
        }

        values.update(kwargs)

        return replace_administrator_capabilities(**values)

    def grant_administrator_capability(self):
        self.replace({self.capability.pk})

        self.assertEqual(
            self.selected(),
            {self.capability.pk},
        )

    def revoke(self):
        return revoke_administrator_capabilities(
            actor=self.owner,
            business_id=self.business.pk,
            membership_id=self.admin_membership.pk,
            capability_ids={self.capability.pk},
            expected_selected=self.selected(),
        )

    def resolve_runtime(self):
        with patch(
            "apps.core.action_authorization.module_status",
            side_effect=module_status,
        ):
            return resolve_action_access(
                actor=self.admin,
                business_id=self.business.pk,
                branch_id=self.branch.pk,
                module_key=self.MODULE,
                resource_code="stock",
                action_code="view",
            )

    def assert_configuration_unavailable(self):
        self.assertNotIn(
            self.capability.pk,
            self.editable(),
        )

        with self.assertRaises(PermissionDenied):
            self.replace({self.capability.pk})

        self.assertEqual(self.selected(), set())

    def test_active_subscription_allows_configuration(self):
        self.assertIn(
            self.capability.pk,
            self.editable(),
        )

        self.grant_administrator_capability()

    def test_active_subscription_allows_runtime_grant(self):
        self.grant_administrator_capability()

        decision = self.resolve_runtime()

        self.assertTrue(decision.granted)
        self.assertEqual(
            decision.reason,
            "administrator_action_grant",
        )

    def test_active_subscription_without_grant_denied(self):
        decision = self.resolve_runtime()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "no_administrator_action_grant",
        )

    def test_no_subscription_denies_configuration(self):
        self.subscription.delete()

        self.assert_configuration_unavailable()

    def test_paused_subscription_denies_configuration(self):
        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assert_configuration_unavailable()

    def test_inactive_plan_denies_configuration(self):
        self.plan.is_active = False
        self.plan.save(update_fields=["is_active"])

        self.assert_configuration_unavailable()

    def test_removed_module_denies_configuration(self):
        self.plan.modules.remove(self.MODULE)

        self.assert_configuration_unavailable()

    def test_suspended_module_denies_configuration(self):
        self.subscription.suspended_modules.add(
            self.MODULE,
        )

        self.assert_configuration_unavailable()

    def test_paused_subscription_denies_runtime(self):
        self.grant_administrator_capability()

        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assertFalse(self.resolve_runtime().granted)

    def test_expired_subscription_denies_runtime(self):
        self.grant_administrator_capability()

        self.subscription.starts_at = (
            timezone.now() - timedelta(days=30)
        )
        self.subscription.ends_at = (
            timezone.now() - timedelta(days=1)
        )
        self.subscription.save(
            update_fields=["starts_at", "ends_at"],
        )

        self.assertFalse(self.resolve_runtime().granted)

    def test_future_subscription_denies_runtime(self):
        self.grant_administrator_capability()

        self.subscription.starts_at = (
            timezone.now() + timedelta(days=1)
        )
        self.subscription.save(update_fields=["starts_at"])

        self.assertFalse(self.resolve_runtime().granted)

    def test_suspended_module_denies_runtime(self):
        self.grant_administrator_capability()

        self.subscription.suspended_modules.add(
            self.MODULE,
        )

        self.assertFalse(self.resolve_runtime().granted)

    def test_removed_module_denies_runtime(self):
        self.grant_administrator_capability()

        self.plan.modules.remove(self.MODULE)

        self.assertFalse(self.resolve_runtime().granted)

    def test_inactive_plan_denies_runtime(self):
        self.grant_administrator_capability()

        self.plan.is_active = False
        self.plan.save(update_fields=["is_active"])

        self.assertFalse(self.resolve_runtime().granted)

    def test_missing_dependency_denies_runtime(self):
        self.grant_administrator_capability()

        dependencies = set(
            required_modules(
                self.MODULE,
                deployment_catalog(),
            )
        ) - {self.MODULE}

        self.assertTrue(
            dependencies,
            "Inventory must declare a dependency.",
        )

        self.plan.modules.remove(
            sorted(dependencies)[0],
        )

        self.assertFalse(self.resolve_runtime().granted)

    def test_missing_warehouse_denies_runtime(self):
        self.grant_administrator_capability()

        self.warehouse.is_active = False
        self.warehouse.save(update_fields=["is_active"])

        decision = self.resolve_runtime()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "setup_incomplete",
        )

    def test_other_business_subscription_not_inherited(self):
        self.grant_administrator_capability()

        self.subscription.business = self.other
        self.subscription.save(update_fields=["business"])

        self.assertFalse(self.resolve_runtime().granted)

    def test_subscription_pause_preserves_stored_grant(self):
        self.grant_administrator_capability()

        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.replace(set())

        self.assertEqual(
            self.selected(),
            {self.capability.pk},
        )
        self.assertFalse(self.resolve_runtime().granted)

    def test_restored_subscription_restores_eligible_access(self):
        self.grant_administrator_capability()

        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assertFalse(self.resolve_runtime().granted)

        self.subscription.is_active = True
        self.subscription.save(update_fields=["is_active"])

        self.assertTrue(self.resolve_runtime().granted)

    def test_permanent_revocation_during_suspension(self):
        self.grant_administrator_capability()

        self.subscription.suspended_modules.add(
            self.MODULE,
        )

        self.assertFalse(self.resolve_runtime().granted)

        self.revoke()

        self.assertEqual(self.selected(), set())

        self.subscription.suspended_modules.remove(
            self.MODULE,
        )

        decision = self.resolve_runtime()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "no_administrator_action_grant",
        )

    def test_subscription_change_invalidates_review(self):
        reviewed = self.editable()

        self.assertIn(
            self.capability.pk,
            reviewed,
        )

        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        with self.assertRaises(ValidationError):
            self.replace(
                set(),
                expected_editable=reviewed,
            )

        self.assertEqual(self.selected(), set())

    def test_untrusted_module_definition_denies_runtime(self):
        self.grant_administrator_capability()

        type(self.module).objects.filter(
            pk=self.MODULE,
        ).update(definition={})

        self.assertFalse(self.resolve_runtime().granted)
