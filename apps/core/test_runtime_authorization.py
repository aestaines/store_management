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

    def assert_runtime_after_writer(
        self,
        mutation,
        *,
        expected,
        rollback=False,
        before_release=None,
    ):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        from django.db import (
            close_old_connections,
            connections,
            transaction,
        )

        from apps.accounts.models import User
        from apps.core.transaction_security import (
            lock_business_for_operation,
        )
        from apps.stores.models import BusinessEntity

        attempting = Event()
        acquired = Event()
        entered = Event()

        business_table = BusinessEntity._meta.db_table.lower()

        def observe(execute, sql, params, many, context):
            locking = (
                business_table in sql.lower()
                and "FOR UPDATE" in sql.upper()
            )

            if locking:
                attempting.set()

            result = execute(sql, params, many, context)

            if locking:
                acquired.set()

            return result

        def worker():
            close_old_connections()

            try:
                actor = User.objects.get(pk=self.staff.pk)

                with connections["default"].execute_wrapper(
                    observe,
                ):
                    try:
                        with self.runtime(actor=actor):
                            entered.set()

                        return "authorized"

                    except PermissionDenied:
                        return "denied"

            finally:
                connections["default"].close()

        with ThreadPoolExecutor(max_workers=1) as executor:
            with transaction.atomic():
                lock_business_for_operation(self.business.pk)

                future = executor.submit(worker)

                self.assertTrue(attempting.wait(10))
                self.assertFalse(acquired.wait(0.5))
                self.assertFalse(entered.is_set())

                mutation()

                if before_release is not None:
                    before_release()

                if rollback:
                    transaction.set_rollback(True)

            result = future.result(timeout=20)

        self.assertTrue(acquired.is_set())
        self.assertEqual(result, expected)

        self.assertEqual(
            entered.is_set(),
            expected == "authorized",
        )

    def test_permission_revoked_while_runtime_waits(self):
        with self.runtime():
            pass

        self.assert_runtime_after_writer(
            lambda: JobPositionCapability.objects.filter(
                pk=self.grant.pk,
            ).update(is_active=False),
            expected="denied",
        )

        self.assert_denied()

    def test_permission_revocation_rollback_preserves_access(self):
        self.assert_runtime_after_writer(
            lambda: JobPositionCapability.objects.filter(
                pk=self.grant.pk,
            ).update(is_active=False),
            expected="authorized",
            rollback=True,
        )

        with self.runtime():
            pass

    def test_subscription_paused_while_runtime_waits(self):
        from apps.core.models import BusinessSubscription

        self.assert_runtime_after_writer(
            lambda: BusinessSubscription.objects.filter(
                pk=self.subscription.pk,
            ).update(is_active=False),
            expected="denied",
        )

        self.assert_denied()

    def test_subscription_pause_rollback_preserves_access(self):
        from apps.core.models import BusinessSubscription

        self.assert_runtime_after_writer(
            lambda: BusinessSubscription.objects.filter(
                pk=self.subscription.pk,
            ).update(is_active=False),
            expected="authorized",
            rollback=True,
        )

        with self.runtime():
            pass

    def test_subscription_expires_while_runtime_waits(self):
        from time import sleep

        from apps.core.models import BusinessSubscription

        def expire_before_release():
            expiry = timezone.now() + timedelta(seconds=2)

            BusinessSubscription.objects.filter(
                pk=self.subscription.pk,
            ).update(ends_at=expiry)

            remaining = (
                expiry - timezone.now()
            ).total_seconds()

            sleep(max(0, remaining) + 0.1)

            self.assertGreaterEqual(
                timezone.now(),
                expiry,
            )

        self.assert_runtime_after_writer(
            lambda: None,
            expected="denied",
            before_release=expire_before_release,
        )

        self.assert_denied()

    def test_dependency_unavailable_denies_runtime(self):
        from apps.core.entitlements import (
            deployment_catalog,
            required_modules,
        )
        from apps.core.models import RegisteredModule

        required = required_modules(
            self.MODULE,
            deployment_catalog(),
        )

        self.assertIsNotNone(required)

        dependencies = required - {self.MODULE}

        self.assertTrue(dependencies)

        dependency = sorted(dependencies)[0]

        with self.runtime():
            pass

        RegisteredModule.objects.filter(
            pk=dependency,
        ).update(enabled=False)

        self.assert_denied()
        self.assert_denied(actor=self.owner)

        RegisteredModule.objects.filter(
            pk=dependency,
        ).update(enabled=True)

        with self.runtime():
            pass

    def test_restoration_while_waiting_preserves_revocation(self):
        from apps.core.models import BusinessSubscription

        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        JobPositionCapability.objects.filter(
            pk=self.grant.pk,
        ).update(is_active=False)

        self.assert_runtime_after_writer(
            lambda: BusinessSubscription.objects.filter(
                pk=self.subscription.pk,
            ).update(is_active=True),
            expected="denied",
        )

        self.subscription.refresh_from_db()

        self.assertTrue(self.subscription.is_active)
        self.assert_denied()

        with self.runtime(actor=self.owner):
            pass
