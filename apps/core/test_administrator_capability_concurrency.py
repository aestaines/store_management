from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections, connections
from django.test import TransactionTestCase, skipUnlessDBFeature

from apps.accounts.business_access import (
    deactivate_business_membership,
    transfer_business_ownership,
)
from apps.accounts.models import BusinessEntityMembership, User
from apps.audit_logs.models import AuditLog
from apps.core import (
    test_administrator_capability_subscription as fixtures,
)
from apps.core.administrator_capability_access import (
    editable_administrator_capabilities,
    replace_administrator_capabilities,
    revoke_administrator_capabilities,
)


@skipUnlessDBFeature("has_select_for_update")
class AdministratorCapabilityConcurrencyTests(TransactionTestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.AdministratorCapabilitySubscriptionTests.setUp(self)

        self.editable_ids = editable_administrator_capabilities(
            self.business.pk,
        )

        self.assertIn(
            self.capability.pk,
            self.editable_ids,
        )

        self.assertIn(
            self.adjust.pk,
            self.editable_ids,
        )

    def selected(self):
        return set(
            self.admin_membership.capability_grants.values_list(
                "capability_id",
                flat=True,
            )
        )

    def replace(self, actor, requested, previous):
        return replace_administrator_capabilities(
            actor=actor,
            business_id=self.business.pk,
            membership_id=self.admin_membership.pk,
            capability_ids=set(requested),
            expected_selected=set(previous),
            expected_editable=set(self.editable_ids),
        )

    def revoke(self, actor, requested, previous):
        return revoke_administrator_capabilities(
            actor=actor,
            business_id=self.business.pk,
            membership_id=self.admin_membership.pk,
            capability_ids=set(requested),
            expected_selected=set(previous),
        )

    def seed_grants(self, requested):
        self.replace(
            self.owner,
            requested,
            self.selected(),
        )

    def submit(self, barrier, operation):
        close_old_connections()

        try:
            actor = User.objects.get(pk=self.owner.pk)

            barrier.wait(timeout=15)

            try:
                operation(actor)
                return "saved"

            except ValidationError:
                return "stale"

            except PermissionDenied:
                return "denied"

        finally:
            connections.close_all()

    def compete(self, first_operation, second_operation):
        barrier = Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(
                self.submit,
                barrier,
                first_operation,
            )

            second = executor.submit(
                self.submit,
                barrier,
                second_operation,
            )

            return [
                first.result(timeout=60),
                second.result(timeout=60),
            ]

    def audit_entries(self, message):
        return AuditLog.objects.filter(
            module="accounts",
            record_type=self.admin_membership._meta.label,
            record_id=str(self.admin_membership.pk),
            message=message,
        )

    def test_competing_grant_updates_reject_stale_snapshot(self):
        first_ids = {self.capability.pk}
        second_ids = {self.adjust.pk}

        results = self.compete(
            lambda actor: self.replace(
                actor, first_ids, set(),
            ),
            lambda actor: self.replace(
                actor, second_ids, set(),
            ),
        )

        self.assertCountEqual(
            results,
            ["saved", "stale"],
        )

        expected = (
            first_ids
            if results[0] == "saved"
            else second_ids
        )

        self.assertEqual(self.selected(), expected)

        audit = self.audit_entries(
            "Administrator capability access replaced.",
        )

        self.assertEqual(audit.count(), 1)

        self.assertEqual(
            audit.get().new_values["capability_ids"],
            sorted(expected),
        )

    def test_replacement_and_revocation_do_not_lose_updates(self):
        previous = {self.capability.pk}

        self.seed_grants(previous)

        replacement = {
            self.capability.pk,
            self.adjust.pk,
        }

        results = self.compete(
            lambda actor: self.replace(
                actor, replacement, previous,
            ),
            lambda actor: self.revoke(
                actor, previous, previous,
            ),
        )

        self.assertCountEqual(
            results,
            ["saved", "stale"],
        )

        expected = (
            replacement
            if results[0] == "saved"
            else set()
        )

        self.assertEqual(self.selected(), expected)

    def test_grant_assignment_and_deactivation_are_serialized(self):
        def deactivate(actor):
            deactivate_business_membership(
                actor=actor,
                business_entity=self.business.pk,
                user=User.objects.get(pk=self.admin.pk),
            )

        results = self.compete(
            lambda actor: self.replace(
                actor,
                {self.capability.pk},
                set(),
            ),
            deactivate,
        )

        self.assertEqual(results[1], "saved")
        self.assertIn(results[0], {"saved", "denied"})

        self.admin_membership.refresh_from_db()

        self.assertFalse(self.admin_membership.is_active)
        self.assertEqual(self.selected(), set())

    def test_grant_assignment_and_ownership_transfer_are_serialized(self):
        def transfer(actor):
            transfer_business_ownership(
                actor=actor,
                business_entity=self.business.pk,
                new_owner=User.objects.get(pk=self.admin.pk),
            )

        results = self.compete(
            lambda actor: self.replace(
                actor,
                {self.capability.pk},
                set(),
            ),
            transfer,
        )

        self.assertEqual(results[1], "saved")
        self.assertIn(results[0], {"saved", "denied"})

        self.business.refresh_from_db()
        self.admin_membership.refresh_from_db()

        self.assertEqual(
            self.business.primary_owner_id,
            self.admin.pk,
        )

        self.assertEqual(
            self.admin_membership.role,
            BusinessEntityMembership.Role.OWNER,
        )

        self.assertEqual(self.selected(), set())

        former_owner = BusinessEntityMembership.objects.get(
            business_entity=self.business,
            user=self.owner,
        )

        self.assertEqual(
            former_owner.role,
            BusinessEntityMembership.Role.ADMINISTRATOR,
        )

        self.assertFalse(
            former_owner.capability_grants.exists(),
        )

    def test_concurrent_revocations_reject_stale_snapshot(self):
        previous = {self.capability.pk}

        self.seed_grants(previous)

        results = self.compete(
            lambda actor: self.revoke(
                actor, previous, previous,
            ),
            lambda actor: self.revoke(
                actor, previous, previous,
            ),
        )

        self.assertCountEqual(
            results,
            ["saved", "stale"],
        )

        self.assertEqual(self.selected(), set())

        audit = self.audit_entries(
            "Administrator capabilities permanently revoked.",
        )

        self.assertEqual(audit.count(), 1)
