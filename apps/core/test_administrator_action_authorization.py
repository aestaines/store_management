from unittest.mock import patch

from django.test import TestCase

from apps.accounts.models import UserStoreAssignment
from apps.core import test_administrator_capability_storage as fixtures
from apps.core.action_authorization import resolve_action_access
from apps.core.entitlements import ModuleStatus
from apps.core.models import AdministratorCapabilityGrant


POLICY = "apps.core.action_security_policy.DELEGABLE_ACTIONS"


class AdministratorActionAuthorizationTests(TestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.AdministratorCapabilityStorageTests.setUp(self)

        self.delegate.store = self.branch
        self.delegate.save(update_fields=["store"])

        self.delegate_assignment = UserStoreAssignment.objects.create(
            user=self.delegate,
            store=self.branch,
            is_active=True,
        )

        self.view_key = f"{self.MODULE}.stock.view"
        self.adjust_key = f"{self.MODULE}.stock.adjust"

        policy_patch = patch(
            POLICY,
            frozenset({self.view_key, self.adjust_key}),
        )
        policy_patch.start()
        self.addCleanup(policy_patch.stop)

    def resolve(self, **kwargs):
        values = {
            "actor": self.delegate,
            "business_id": self.business.pk,
            "branch_id": self.branch.pk,
            "module_key": self.MODULE,
            "resource_code": "stock",
            "action_code": "view",
        }
        values.update(kwargs)
        return resolve_action_access(**values)

    def create_grant(self, capability=None, membership=None):
        return AdministratorCapabilityGrant.objects.create(
            membership=membership or self.membership,
            capability=capability or self.capability,
        )

    def test_explicit_administrator_grant_authorizes_action(self):
        self.create_grant()

        decision = self.resolve()

        self.assertTrue(decision.granted)
        self.assertEqual(
            decision.reason,
            "administrator_action_grant",
        )

    def test_administrator_without_grant_denied(self):
        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "no_administrator_action_grant",
        )

    def test_grant_does_not_authorize_other_action(self):
        self.create_grant()

        decision = self.resolve(action_code="adjust")

        self.assertFalse(decision.granted)

    def test_explicit_sensitive_action_grant(self):
        self.create_grant(capability=self.adjust)

        decision = self.resolve(action_code="adjust")

        self.assertTrue(decision.granted)

    def test_empty_delegation_policy_denies_existing_grant(self):
        self.create_grant()

        with patch(POLICY, frozenset()):
            decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "action_delegation_not_enabled",
        )

    def test_removed_delegation_policy_denies_action(self):
        self.create_grant()

        with patch(POLICY, frozenset({self.adjust_key})):
            decision = self.resolve()

        self.assertFalse(decision.granted)

    def test_revoked_grant_denies_immediately(self):
        grant = self.create_grant()

        self.assertTrue(self.resolve().granted)

        grant.delete()

        self.assertFalse(self.resolve().granted)

    def test_foreign_business_grant_does_not_authorize(self):
        self.create_grant(
            membership=self.other_membership,
        )

        self.assertFalse(self.resolve().granted)

    def test_cross_business_branch_denied(self):
        self.create_grant()

        decision = self.resolve(
            branch_id=self.other_branch.pk,
        )

        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "invalid_branch")

    def test_unassigned_branch_denied(self):
        self.create_grant()

        self.delegate_assignment.delete()

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "branch_not_assigned",
        )

    def test_inactive_branch_assignment_denied(self):
        self.create_grant()

        self.delegate_assignment.is_active = False
        self.delegate_assignment.save()

        self.assertFalse(self.resolve().granted)

    def test_inactive_administrator_membership_denied(self):
        self.create_grant()

        self.membership.is_active = False
        self.membership.save()

        self.assertFalse(self.resolve().granted)

    def test_inactive_administrator_account_denied(self):
        self.create_grant()

        type(self.delegate).objects.filter(
            pk=self.delegate.pk,
        ).update(is_active=False)

        self.assertFalse(self.resolve().granted)

    def test_platform_staff_account_denied(self):
        self.create_grant()

        type(self.delegate).objects.filter(
            pk=self.delegate.pk,
        ).update(is_staff=True)

        self.assertFalse(self.resolve().granted)

    def test_superuser_account_denied(self):
        self.create_grant()

        type(self.delegate).objects.filter(
            pk=self.delegate.pk,
        ).update(is_superuser=True)

        self.assertFalse(self.resolve().granted)

    def test_inactive_business_denied(self):
        self.create_grant()

        type(self.business).objects.filter(
            pk=self.business.pk,
        ).update(is_active=False)

        self.assertFalse(self.resolve().granted)

    def test_inactive_branch_denied(self):
        self.create_grant()

        type(self.branch).objects.filter(
            pk=self.branch.pk,
        ).update(is_active=False)

        self.assertFalse(self.resolve().granted)

    def test_inactive_capability_denied(self):
        self.create_grant()

        type(self.capability).objects.filter(
            pk=self.capability.pk,
        ).update(is_active=False)

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "unavailable_capability",
        )

    def test_inactive_resource_denied(self):
        self.create_grant()

        type(self.resource).objects.filter(
            pk=self.resource.pk,
        ).update(is_active=False)

        self.assertFalse(self.resolve().granted)

    def test_inactive_action_denied(self):
        self.create_grant()

        type(self.action).objects.filter(
            pk=self.action.pk,
        ).update(is_active=False)

        self.assertFalse(self.resolve().granted)

    def test_disabled_module_denied(self):
        self.create_grant()

        type(self.module).objects.filter(
            pk=self.module.pk,
        ).update(enabled=False)

        self.assertFalse(self.resolve().granted)

    def test_unavailable_module_denied(self):
        self.create_grant()

        type(self.module).objects.filter(
            pk=self.module.pk,
        ).update(available=False)

        self.assertFalse(self.resolve().granted)

    def test_subscription_denial_overrides_explicit_grant(self):
        self.create_grant()

        with patch(
            "apps.core.action_authorization.module_status",
            return_value=ModuleStatus(False, "outside_plan"),
        ):
            decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "outside_plan")

    def test_incomplete_module_setup_denies_grant(self):
        self.create_grant()

        with patch(
            "apps.core.action_authorization.module_status",
            return_value=ModuleStatus(
                True,
                "setup_incomplete",
                ("warehouse",),
            ),
        ):
            decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "setup_incomplete",
        )

    def test_owner_access_remains_independent_of_delegation(self):
        with patch(POLICY, frozenset()):
            decision = self.resolve(actor=self.owner)

        self.assertTrue(decision.granted)
        self.assertEqual(decision.reason, "owner_action")

    def test_personnel_position_access_remains_unchanged(self):
        decision = self.resolve(actor=self.staff)

        self.assertTrue(decision.granted)
        self.assertEqual(
            decision.reason,
            "position_action_grant",
        )

    def test_unknown_action_denied(self):
        self.create_grant()

        decision = self.resolve(
            action_code="unregistered_action",
        )

        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "unknown_action")

    def test_missing_scope_denied(self):
        self.create_grant()

        decision = self.resolve(branch_id=None)

        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "missing_scope")
