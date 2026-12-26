"""Verify existing security writers share tenant coordination locks."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

from django.core.exceptions import PermissionDenied
from django.db import close_old_connections, connections
from django.test import TransactionTestCase, skipUnlessDBFeature

from apps.accounts.business_access import (
    add_business_administrator,
    business_administration_role,
    deactivate_business_membership,
    transfer_business_ownership,
)
from apps.accounts.models import BusinessEntityMembership
from apps.core.transaction_security import (
    coordinated_business_transaction,
)


@skipUnlessDBFeature("has_select_for_update")
class SecurityWriterCoordinationTests(TransactionTestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        from apps.core.test_action_authorization import (
            ActionAuthorizationTests,
        )

        ActionAuthorizationTests.setUp(self)

        self.admin_membership = add_business_administrator(
            actor=self.owner,
            business_entity=self.business,
            user=self.admin,
        )

    def assert_writer_waits(self, operation):
        started = Event()
        completed = Event()

        def worker():
            close_old_connections()

            try:
                started.set()
                operation()
                completed.set()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as executor:
            with coordinated_business_transaction(
                self.business.pk
            ):
                future = executor.submit(worker)

                self.assertTrue(
                    started.wait(timeout=10)
                )

                self.assertFalse(
                    completed.wait(timeout=0.5),
                    "Security writer bypassed the tenant lock.",
                )

            future.result(timeout=15)

        self.assertTrue(completed.is_set())

    def test_administrator_appointment_waits(self):
        deactivate_business_membership(
            actor=self.owner,
            business_entity=self.business,
            user=self.admin,
        )

        self.assert_writer_waits(
            lambda: add_business_administrator(
                actor=self.owner,
                business_entity=self.business,
                user=self.admin,
            )
        )

        self.admin_membership.refresh_from_db()

        self.assertTrue(
            self.admin_membership.is_active
        )

    def test_administrator_deactivation_waits(self):
        self.assert_writer_waits(
            lambda: deactivate_business_membership(
                actor=self.owner,
                business_entity=self.business,
                user=self.admin,
            )
        )

        self.admin_membership.refresh_from_db()

        self.assertFalse(
            self.admin_membership.is_active
        )

    def test_ownership_transfer_waits(self):
        self.assert_writer_waits(
            lambda: transfer_business_ownership(
                actor=self.owner,
                business_entity=self.business,
                new_owner=self.admin,
            )
        )

        self.business.refresh_from_db()

        self.assertEqual(
            self.business.primary_owner_id,
            self.admin.pk,
        )

    def test_revocation_visible_to_next_transaction(self):
        deactivate_business_membership(
            actor=self.owner,
            business_entity=self.business,
            user=self.admin,
        )

        with coordinated_business_transaction(
            self.business.pk
        ) as business:

            self.assertIsNone(
                business_administration_role(
                    self.admin,
                    business,
                )
            )

    def test_ownership_change_visible_to_next_transaction(self):
        transfer_business_ownership(
            actor=self.owner,
            business_entity=self.business,
            new_owner=self.admin,
        )

        with coordinated_business_transaction(
            self.business.pk
        ) as business:

            self.assertEqual(
                business_administration_role(
                    self.admin,
                    business,
                ),
                "owner",
            )

            self.assertEqual(
                business_administration_role(
                    self.owner,
                    business,
                ),
                "administrator",
            )

    def test_membership_change_rolls_back(self):
        with self.assertRaises(ValueError):
            with coordinated_business_transaction(
                self.business.pk
            ):
                deactivate_business_membership(
                    actor=self.owner,
                    business_entity=self.business,
                    user=self.admin,
                )

                raise ValueError(
                    "Simulated transaction failure."
                )

        self.admin_membership.refresh_from_db()

        self.assertTrue(
            self.admin_membership.is_active
        )

    def test_ownership_transfer_rolls_back(self):
        with self.assertRaises(ValueError):
            with coordinated_business_transaction(
                self.business.pk
            ):
                transfer_business_ownership(
                    actor=self.owner,
                    business_entity=self.business,
                    new_owner=self.admin,
                )

                raise ValueError(
                    "Simulated transaction failure."
                )

        self.business.refresh_from_db()
        self.admin_membership.refresh_from_db()

        self.assertEqual(
            self.business.primary_owner_id,
            self.owner.pk,
        )

        self.assertEqual(
            self.admin_membership.role,
            BusinessEntityMembership.Role.ADMINISTRATOR,
        )

    def test_delegated_administrator_cannot_revoke_owner(self):
        with self.assertRaises(PermissionDenied):
            with coordinated_business_transaction(
                self.business.pk
            ):
                deactivate_business_membership(
                    actor=self.admin,
                    business_entity=self.business,
                    user=self.owner,
                )

        self.business.refresh_from_db()

        self.assertEqual(
            self.business.primary_owner_id,
            self.owner.pk,
        )

    def test_unrelated_business_writer_is_not_blocked(self):
        completed = Event()

        def worker():
            close_old_connections()

            try:
                add_business_administrator(
                    actor=self.owner,
                    business_entity=self.other,
                    user=self.admin,
                )

                completed.set()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as executor:
            with coordinated_business_transaction(
                self.business.pk
            ):
                future = executor.submit(worker)

                self.assertTrue(
                    completed.wait(timeout=10),
                    "Unrelated business writer was blocked.",
                )

            future.result(timeout=15)

        self.assertTrue(
            BusinessEntityMembership.objects.filter(
                business_entity=self.other,
                user=self.admin,
                role=BusinessEntityMembership.Role.ADMINISTRATOR,
                is_active=True,
            ).exists()
        )
