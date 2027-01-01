from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from apps.accounts.models import PersonnelPermissionOverride
from apps.core.test_action_authorization import ActionAuthorizationTests
from apps.organization.models import (
    JobPositionCapability,
    PersonnelCapabilityOverride,
    PersonnelPositionAssignment,
)


class PersonnelCapabilityStorageTests(ActionAuthorizationTests):

    def setUp(self):
        super().setUp()

        appointment = PersonnelPositionAssignment.objects.get(
            ended_at__isnull=True,
        )

        self.target_member = appointment.membership

        self.target_capability = JobPositionCapability.objects.get(
            position=appointment.position,
        ).capability

    def create_override(self, decision="allow"):
        return PersonnelCapabilityOverride.objects.create(
            membership=self.target_member,
            capability=self.target_capability,
            decision=decision,
        )

    def test_storage_explicit_allow(self):
        override = self.create_override("allow")
        override.refresh_from_db()

        self.assertEqual(override.decision, "allow")

    def test_storage_explicit_deny(self):
        override = self.create_override("deny")
        override.refresh_from_db()

        self.assertEqual(override.decision, "deny")

    def test_storage_inherit_by_default(self):
        self.assertFalse(
            self.target_member.capability_overrides.exists()
        )

    def test_storage_change_allow_to_deny(self):
        override = self.create_override("allow")

        override.decision = "deny"
        override.save()
        override.refresh_from_db()

        self.assertEqual(override.decision, "deny")

    def test_storage_reset_to_inherit(self):
        override = self.create_override()
        override.delete()

        self.assertFalse(
            self.target_member.capability_overrides.exists()
        )

    def test_storage_reject_invalid_decision(self):
        with self.assertRaises(ValidationError):
            self.create_override("invalid")

    def test_storage_reject_duplicate_override(self):
        self.create_override()

        with self.assertRaises(ValidationError):
            self.create_override("deny")

    def test_storage_database_unique_constraint(self):
        self.create_override()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                PersonnelCapabilityOverride.objects.bulk_create([
                    PersonnelCapabilityOverride(
                        membership=self.target_member,
                        capability=self.target_capability,
                        decision="deny",
                    )
                ])

    def test_storage_database_decision_constraint(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                PersonnelCapabilityOverride.objects.bulk_create([
                    PersonnelCapabilityOverride(
                        membership=self.target_member,
                        capability=self.target_capability,
                        decision="wrong",
                    )
                ])

    def test_storage_membership_protected(self):
        self.create_override()

        with self.assertRaises(ProtectedError):
            self.target_member.delete()

    def test_storage_capability_protected(self):
        self.create_override()

        with self.assertRaises(ProtectedError):
            self.target_capability.delete()

    def test_storage_timestamps(self):
        override = self.create_override()

        self.assertIsNotNone(override.created_at)
        self.assertIsNotNone(override.updated_at)

    def test_storage_preserves_legacy_overrides(self):
        legacy = PersonnelPermissionOverride.objects.create(
            membership=self.target_member,
            code="view_inventory",
            decision="deny",
        )

        override = self.create_override("allow")
        override.delete()

        legacy.refresh_from_db()

        self.assertEqual(legacy.decision, "deny")

    def test_storage_does_not_create_position_grants(self):
        before = JobPositionCapability.objects.count()

        self.create_override("allow")

        self.assertEqual(
            JobPositionCapability.objects.count(),
            before,
        )

    def test_storage_no_automatic_model_permissions(self):
        self.assertEqual(
            PersonnelCapabilityOverride._meta.default_permissions,
            (),
        )
