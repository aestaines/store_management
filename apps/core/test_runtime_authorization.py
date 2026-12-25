"""Integration tests for transaction-scoped ERP authorization."""

from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

from apps.core import (
    test_combined_authorization_integration as fixtures,
)
from apps.core.action_registry import INVENTORY, action_for
from apps.core.runtime_authorization import (
    authorized_runtime_transaction,
)
from apps.organization.models import JobPositionCapability


@skipUnlessDBFeature("has_select_for_update")
class RuntimeAuthorizationTests(TransactionTestCase):

    MODULE = INVENTORY

    def setUp(self):
        if connection.vendor != "mysql":
            self.skipTest("MySQL or MariaDB required.")

        fixtures.CombinedAuthorizationIntegrationTests.setUp(self)

        self.contract = action_for(
            INVENTORY, "stock", "view",
        )

    def runtime(self, **kwargs):
        arguments = {
            "actor": self.staff,
            "business_id": self.business.pk,
            "branch_id": self.branch.pk,
            "page_key": "inventory.overview",
            "contracts": (self.contract,),
        }

        arguments.update(kwargs)

        return authorized_runtime_transaction(**arguments)

    def assert_denied(self, **kwargs):
        with self.assertRaises(PermissionDenied):
            with self.runtime(**kwargs):
                self.fail("Unauthorized operation was entered.")

    def test_owner_authorized(self):
        with self.runtime(actor=self.owner) as business:
            self.assertEqual(business.pk, self.business.pk)
            self.assertTrue(connection.in_atomic_block)

    def test_personnel_authorized(self):
        with self.runtime() as business:
            self.assertEqual(business.pk, self.business.pk)
            self.assertTrue(connection.in_atomic_block)

    def test_missing_page_grant_denied(self):
        self.page_grant.delete()
        self.assert_denied()

    def test_missing_action_grant_denied(self):
        self.grant.delete()
        self.assert_denied()

    def test_foreign_branch_denied(self):
        self.assert_denied(
            branch_id=self.other_branch.pk,
        )

    def test_owner_foreign_branch_denied(self):
        self.assert_denied(
            actor=self.owner,
            branch_id=self.other_branch.pk,
        )

    def test_platform_account_denied(self):
        self.assert_denied(actor=self.platform)

    def test_page_action_mismatch_denied(self):
        self.assert_denied(
            page_key="inventory.adjustments",
        )

    def test_duplicate_action_denied(self):
        self.assert_denied(
            contracts=(self.contract, self.contract),
        )

    def test_empty_actions_denied(self):
        self.assert_denied(contracts=())

    def test_paused_subscription_denied(self):
        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assert_denied()
        self.assert_denied(actor=self.owner)

    def test_expired_subscription_denied(self):
        self.subscription.ends_at = (
            timezone.now() - timedelta(hours=1)
        )

        self.subscription.save(update_fields=["ends_at"])

        self.assert_denied()

    def test_suspended_module_denied(self):
        self.subscription.suspended_modules.add(
            self.module,
        )

        self.assert_denied()

    def test_restored_subscription_preserves_access(self):
        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assert_denied()

        self.subscription.is_active = True
        self.subscription.save(update_fields=["is_active"])

        with self.runtime():
            self.assertTrue(connection.in_atomic_block)

    def test_restoration_does_not_restore_revoked_grant(self):
        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.grant.delete()

        self.subscription.is_active = True
        self.subscription.save(update_fields=["is_active"])

        self.assert_denied()

    def test_protected_operation_rollback(self):
        grant_id = self.grant.pk

        with self.assertRaisesMessage(
            RuntimeError,
            "Protected operation failed.",
        ):
            with self.runtime():
                JobPositionCapability.objects.filter(
                    pk=grant_id,
                ).delete()

                raise RuntimeError(
                    "Protected operation failed."
                )

        self.assertTrue(
            JobPositionCapability.objects.filter(
                pk=grant_id,
            ).exists()
        )

        with self.runtime():
            self.assertTrue(connection.in_atomic_block)

    def test_fresh_account_state_is_required(self):
        from apps.accounts.models import User

        User.objects.filter(pk=self.staff.pk).update(
            is_active=False,
        )

        self.assert_denied()
