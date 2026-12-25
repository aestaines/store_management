from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.audit_logs.models import AuditLog
from apps.core import test_administrator_capability_storage as fixtures
from apps.core.administrator_capability_access import (
    replace_administrator_capabilities,
)
from apps.core.models import AdministratorCapabilityGrant


SERVICE = "apps.core.administrator_capability_access"


class AdministratorCapabilityAuditTests(TestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.AdministratorCapabilityStorageTests.setUp(self)

        self.eligible = {
            self.capability.pk,
            self.adjust.pk,
        }

        eligibility_patch = patch(
            f"{SERVICE}.editable_capabilities",
            side_effect=lambda business_id: set(self.eligible),
        )
        eligibility_patch.start()
        self.addCleanup(eligibility_patch.stop)

        policy_patch = patch(
            f"{SERVICE}.is_delegable_action",
            return_value=True,
        )
        policy_patch.start()
        self.addCleanup(policy_patch.stop)

    def replace(self, **kwargs):
        values = {
            "actor": self.owner,
            "business_id": self.business.pk,
            "membership_id": self.membership.pk,
            "capability_ids": {self.capability.pk},
            "expected_selected": set(),
            "expected_editable": set(self.eligible),
        }
        values.update(kwargs)
        return replace_administrator_capabilities(**values)

    def audits(self):
        return AuditLog.objects.filter(
            module="accounts",
            record_type=self.membership._meta.label,
            record_id=str(self.membership.pk),
            message="Administrator capability access replaced.",
        )

    def grant_ids(self):
        return set(
            self.membership.capability_grants.values_list(
                "capability_id",
                flat=True,
            )
        )

    def create_grant(self, capability=None):
        return AdministratorCapabilityGrant.objects.create(
            membership=self.membership,
            capability=capability or self.capability,
        )

    def test_grant_creates_persisted_audit(self):
        self.replace()

        audit = self.audits().get()

        self.assertEqual(audit.user_id, self.owner.pk)
        self.assertEqual(
            audit.old_values,
            {"capability_ids": []},
        )
        self.assertEqual(
            audit.new_values,
            {
                "business_entity_id": self.business.pk,
                "capability_ids": [self.capability.pk],
            },
        )

    def test_revocation_creates_persisted_audit(self):
        self.create_grant()

        self.replace(
            capability_ids=set(),
            expected_selected={self.capability.pk},
        )

        audit = self.audits().get()

        self.assertEqual(
            audit.old_values["capability_ids"],
            [self.capability.pk],
        )
        self.assertEqual(
            audit.new_values["capability_ids"],
            [],
        )
        self.assertEqual(self.grant_ids(), set())

    def test_replacement_records_previous_and_new_grants(self):
        self.create_grant()

        self.replace(
            capability_ids={self.adjust.pk},
            expected_selected={self.capability.pk},
        )

        audit = self.audits().get()

        self.assertEqual(
            audit.old_values["capability_ids"],
            [self.capability.pk],
        )
        self.assertEqual(
            audit.new_values["capability_ids"],
            [self.adjust.pk],
        )

    def test_multiple_grants_have_deterministic_audit_order(self):
        self.replace(
            capability_ids=self.eligible,
        )

        audit = self.audits().get()

        self.assertEqual(
            audit.new_values["capability_ids"],
            sorted(self.eligible),
        )

    def test_audit_identifies_correct_business(self):
        self.replace()

        audit = self.audits().get()

        self.assertEqual(
            audit.new_values["business_entity_id"],
            self.business.pk,
        )
        self.assertEqual(
            audit.record_id,
            str(self.membership.pk),
        )

    def test_noop_creates_no_audit(self):
        self.create_grant()

        self.replace(
            expected_selected={self.capability.pk},
        )

        self.assertFalse(self.audits().exists())

    def test_denied_request_creates_no_permission_change_audit(self):
        with self.assertRaises(PermissionDenied):
            self.replace(actor=self.delegate)

        self.assertFalse(self.audits().exists())
        self.assertEqual(self.grant_ids(), set())

    def test_stale_request_creates_no_permission_change_audit(self):
        self.create_grant()

        with self.assertRaises(ValidationError):
            self.replace()

        self.assertFalse(self.audits().exists())

    def test_audit_database_failure_rolls_back_grant(self):
        with patch.object(
            AuditLog,
            "save",
            side_effect=RuntimeError("Audit storage failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.replace()

        self.assertEqual(self.grant_ids(), set())
        self.assertFalse(self.audits().exists())

    def test_audit_database_failure_rolls_back_replacement(self):
        self.create_grant()

        with patch.object(
            AuditLog,
            "save",
            side_effect=RuntimeError("Audit storage failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.replace(
                    capability_ids={self.adjust.pk},
                    expected_selected={self.capability.pk},
                )

        self.assertEqual(
            self.grant_ids(),
            {self.capability.pk},
        )
        self.assertFalse(self.audits().exists())

    def test_sequential_changes_preserve_audit_history(self):
        self.replace()

        self.replace(
            capability_ids={self.adjust.pk},
            expected_selected={self.capability.pk},
        )

        self.replace(
            capability_ids=set(),
            expected_selected={self.adjust.pk},
        )

        history = list(self.audits().order_by("pk"))

        self.assertEqual(len(history), 3)

        self.assertEqual(
            [
                entry.new_values["capability_ids"]
                for entry in history
            ],
            [
                [self.capability.pk],
                [self.adjust.pk],
                [],
            ],
        )

        self.assertEqual(self.grant_ids(), set())

    def test_unavailable_grant_preserved_in_audit(self):
        self.create_grant(capability=self.adjust)
        self.eligible.remove(self.adjust.pk)

        self.replace()

        audit = self.audits().get()

        self.assertEqual(
            audit.old_values["capability_ids"],
            [self.adjust.pk],
        )
        self.assertEqual(
            audit.new_values["capability_ids"],
            sorted([
                self.capability.pk,
                self.adjust.pk,
            ]),
        )
