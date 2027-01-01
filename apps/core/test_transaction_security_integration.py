"""Database integration tests for tenant transaction coordination."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

from django.core.exceptions import PermissionDenied
from django.db import close_old_connections, connections, transaction
from django.test import TransactionTestCase, skipUnlessDBFeature

from apps.stores.models import BusinessEntity

from apps.core.transaction_security import (
    coordinated_business_transaction,
    lock_business_for_operation,
)


@skipUnlessDBFeature("has_select_for_update")
class TransactionSecurityIntegrationTests(TransactionTestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        from apps.core.test_action_authorization import (
            ActionAuthorizationTests,
        )

        # Reuse the existing tenant fixture.
        # TransactionTestCase does not provide TestCase's
        # automatic outer transaction.
        ActionAuthorizationTests.setUp(self)

    def test_active_business_can_be_locked(self):
        with transaction.atomic():
            locked = lock_business_for_operation(
                self.business.pk
            )

            self.assertEqual(
                locked.pk,
                self.business.pk,
            )

    def test_requires_real_transaction(self):
        self.assertFalse(
            connections["default"].in_atomic_block
        )

        with self.assertRaises(RuntimeError):
            lock_business_for_operation(
                self.business.pk
            )

    def test_inactive_business_is_denied(self):
        BusinessEntity.objects.filter(
            pk=self.business.pk
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            with coordinated_business_transaction(
                self.business.pk
            ):
                self.fail("Inactive business was authorized.")

    def test_nonexistent_business_is_denied(self):
        missing_id = (
            BusinessEntity.objects.order_by("-pk")
            .values_list("pk", flat=True)
            .first() + 1
        )

        with self.assertRaises(PermissionDenied):
            with coordinated_business_transaction(
                missing_id
            ):
                self.fail("Missing business was authorized.")

    def test_successful_operation_commits(self):
        with coordinated_business_transaction(
            self.business.pk
        ) as locked:
            locked.is_active = False
            locked.save(update_fields=["is_active"])

        self.business.refresh_from_db()

        self.assertFalse(self.business.is_active)

    def test_failed_operation_rolls_back(self):
        with self.assertRaises(ValueError):
            with coordinated_business_transaction(
                self.business.pk
            ) as locked:
                locked.is_active = False
                locked.save(update_fields=["is_active"])

                raise ValueError("Simulated operation failure.")

        self.business.refresh_from_db()

        self.assertTrue(self.business.is_active)

    def test_permission_denial_rolls_back(self):
        with self.assertRaises(PermissionDenied):
            with coordinated_business_transaction(
                self.business.pk
            ) as locked:
                locked.is_active = False
                locked.save(update_fields=["is_active"])

                raise PermissionDenied("Simulated denial.")

        self.business.refresh_from_db()

        self.assertTrue(self.business.is_active)

    def test_other_business_is_not_modified(self):
        original = self.other.is_active

        with coordinated_business_transaction(
            self.business.pk
        ) as locked:
            locked.is_active = False
            locked.save(update_fields=["is_active"])

        self.other.refresh_from_db()

        self.assertEqual(
            self.other.is_active,
            original,
        )

    def test_nested_transaction_rolls_back_with_outer(self):
        with self.assertRaises(ValueError):
            with transaction.atomic():
                with coordinated_business_transaction(
                    self.business.pk
                ) as locked:
                    locked.is_active = False
                    locked.save(update_fields=["is_active"])

                raise ValueError("Outer transaction failed.")

        self.business.refresh_from_db()

        self.assertTrue(self.business.is_active)

    def test_same_business_transactions_are_serialized(self):
        business_id = self.business.pk

        first_locked = Event()
        second_attempting = Event()
        second_locked = Event()
        release_first = Event()

        def first_worker():
            close_old_connections()

            try:
                with coordinated_business_transaction(
                    business_id
                ):
                    first_locked.set()

                    if not release_first.wait(timeout=15):
                        raise TimeoutError(
                            "First transaction was not released."
                        )
            finally:
                connections.close_all()

        def second_worker():
            close_old_connections()

            try:
                second_attempting.set()

                with coordinated_business_transaction(
                    business_id
                ):
                    second_locked.set()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(first_worker)

            try:
                self.assertTrue(
                    first_locked.wait(timeout=10)
                )

                second = executor.submit(second_worker)

                self.assertTrue(
                    second_attempting.wait(timeout=10)
                )

                self.assertFalse(
                    second_locked.wait(timeout=0.5),
                    "Second transaction acquired a held lock.",
                )
            finally:
                release_first.set()

            first.result(timeout=15)
            second.result(timeout=15)

        self.assertTrue(second_locked.is_set())

    def test_different_businesses_can_lock_independently(self):
        first_id = self.business.pk
        second_id = self.other.pk

        first_locked = Event()
        second_locked = Event()
        release_first = Event()

        def first_worker():
            close_old_connections()

            try:
                with coordinated_business_transaction(first_id):
                    first_locked.set()

                    if not release_first.wait(timeout=15):
                        raise TimeoutError(
                            "First transaction was not released."
                        )
            finally:
                connections.close_all()

        def second_worker():
            close_old_connections()

            try:
                with coordinated_business_transaction(second_id):
                    second_locked.set()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(first_worker)

            try:
                self.assertTrue(
                    first_locked.wait(timeout=10)
                )

                second = executor.submit(second_worker)

                self.assertTrue(
                    second_locked.wait(timeout=5),
                    "An unrelated business lock was blocked.",
                )
            finally:
                release_first.set()

            first.result(timeout=15)
            second.result(timeout=15)


