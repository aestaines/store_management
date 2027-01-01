from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.core.exceptions import ValidationError
from django.db import close_old_connections, connections
from django.test import TransactionTestCase, skipUnlessDBFeature

from apps.accounts.models import User
from apps.organization import test_personnel_capability_integration as fixtures
from apps.organization.personnel_capability_assignments import (
    editable_capabilities,
    replace_personnel_capability_overrides,
)


@skipUnlessDBFeature("has_select_for_update")
class PersonnelCapabilityConcurrencyTests(TransactionTestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.PersonnelCapabilityIntegrationTests.setUp(self)

    def submit(self, barrier, decision, editable, previous):
        close_old_connections()

        try:
            actor = User.objects.get(pk=self.owner.pk)

            barrier.wait(timeout=15)

            try:
                replace_personnel_capability_overrides(
                    actor=actor,
                    business_id=self.business.pk,
                    membership_id=self.member.pk,
                    overrides={
                        self.capability_id: decision,
                    },
                    expected_editable=set(editable),
                    expected_overrides=dict(previous),
                )

                return ("saved", decision)

            except ValidationError:
                return ("stale", decision)

        finally:
            connections.close_all()

    def test_concurrent_changes_do_not_overwrite_each_other(self):
        editable = editable_capabilities(self.business.pk)

        self.assertIn(self.capability_id, editable)

        previous = {}
        barrier = Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(
                self.submit,
                barrier,
                "allow",
                editable,
                previous,
            )

            second = executor.submit(
                self.submit,
                barrier,
                "deny",
                editable,
                previous,
            )

            results = [
                first.result(timeout=30),
                second.result(timeout=30),
            ]

        saved = [
            decision
            for status, decision in results
            if status == "saved"
        ]

        stale = [
            decision
            for status, decision in results
            if status == "stale"
        ]

        self.assertEqual(len(saved), 1)
        self.assertEqual(len(stale), 1)

        current = dict(
            self.member.capability_overrides.values_list(
                "capability_id",
                "decision",
            )
        )

        self.assertEqual(
            current,
            {self.capability_id: saved[0]},
        )

        audit = fixtures.PersonnelCapabilityIntegrationTests.audit_entries(
            self
        )

        self.assertEqual(audit.count(), 1)

        self.assertEqual(
            audit.get().new_values["capability_overrides"],
            {str(self.capability_id): saved[0]},
        )
