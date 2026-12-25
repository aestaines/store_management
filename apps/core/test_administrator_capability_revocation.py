from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.audit_logs.models import AuditLog
from apps.core import test_administrator_capability_storage as fixtures
from apps.core.administrator_capability_access import (
    revoke_administrator_capabilities,
)
from apps.core.models import AdministratorCapabilityGrant


class AdministratorCapabilityRevocationTests(TestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.AdministratorCapabilityStorageTests.setUp(self)

        self.grant = AdministratorCapabilityGrant.objects.create(
            membership=self.membership,
            capability=self.capability,
        )

    def selected(self, membership=None):
        member = membership or self.membership

        return set(
            member.capability_grants.values_list(
                "capability_id",
                flat=True,
            )
        )

    def revoke(self, **kwargs):
        values = {
            "actor": self.owner,
            "business_id": self.business.pk,
            "membership_id": self.membership.pk,
            "capability_ids": {self.capability.pk},
            "expected_selected": self.selected(),
        }
        values.update(kwargs)

        return revoke_administrator_capabilities(**values)

    def audit_entries(self):
        return AuditLog.objects.filter(
            module="accounts",
            record_type=self.membership._meta.label,
            record_id=str(self.membership.pk),
            message="Administrator capabilities permanently revoked.",
        )

    def test_owner_can_revoke_existing_capability(self):
        self.revoke()

        self.assertEqual(self.selected(), set())

    def test_inactive_capability_can_be_revoked(self):
        type(self.capability).objects.filter(
            pk=self.capability.pk,
        ).update(is_active=False)

        self.revoke()

        self.assertEqual(self.selected(), set())

    def test_disabled_module_capability_can_be_revoked(self):
        type(self.module).objects.filter(
            pk=self.module.pk,
        ).update(enabled=False)

        self.revoke()

        self.assertEqual(self.selected(), set())

    def test_unavailable_module_capability_can_be_revoked(self):
        type(self.module).objects.filter(
            pk=self.module.pk,
        ).update(available=False)

        self.revoke()

        self.assertEqual(self.selected(), set())

    def test_revocation_does_not_depend_on_editable_capabilities(self):
        with patch(
            "apps.core.administrator_capability_access."
            "editable_administrator_capabilities",
            side_effect=AssertionError(
                "Revocation must not require entitlement."
            ),
        ):
            self.revoke()

        self.assertEqual(self.selected(), set())

    def test_inactive_membership_grants_can_be_revoked(self):
        self.membership.is_active = False
        self.membership.save()

        self.revoke()

        self.assertEqual(self.selected(), set())

    def test_inactive_administrator_grants_can_be_revoked(self):
        type(self.delegate).objects.filter(
            pk=self.delegate.pk,
        ).update(is_active=False)

        self.revoke()

        self.assertEqual(self.selected(), set())

    def test_partial_revocation_preserves_other_grants(self):
        AdministratorCapabilityGrant.objects.create(
            membership=self.membership,
            capability=self.adjust,
        )

        self.revoke()

        self.assertEqual(
            self.selected(),
            {self.adjust.pk},
        )

    def test_other_business_grants_are_preserved(self):
        AdministratorCapabilityGrant.objects.create(
            membership=self.other_membership,
            capability=self.capability,
        )

        self.revoke()

        self.assertEqual(self.selected(), set())
        self.assertEqual(
            self.selected(self.other_membership),
            {self.capability.pk},
        )

    def test_foreign_membership_cannot_be_modified(self):
        with self.assertRaises(PermissionDenied):
            self.revoke(
                membership_id=self.other_membership.pk,
            )

        self.assertEqual(
            self.selected(),
            {self.capability.pk},
        )

    def test_administrator_cannot_revoke_own_grants(self):
        with self.assertRaises(PermissionDenied):
            self.revoke(actor=self.delegate)

        self.assertEqual(
            self.selected(),
            {self.capability.pk},
        )

    def test_platform_administrator_cannot_revoke_tenant_grants(self):
        with self.assertRaises(PermissionDenied):
            self.revoke(actor=self.platform)

        self.assertEqual(
            self.selected(),
            {self.capability.pk},
        )

    def test_stale_snapshot_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.revoke(expected_selected=set())

        self.assertEqual(
            self.selected(),
            {self.capability.pk},
        )

    def test_ungranted_capability_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.revoke(
                capability_ids={self.adjust.pk},
            )

        self.assertEqual(
            self.selected(),
            {self.capability.pk},
        )

    def test_invalid_identifiers_are_rejected(self):
        for invalid in (
            {True},
            {"1"},
            {-1},
            {0},
            None,
        ):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValidationError):
                    self.revoke(capability_ids=invalid)

    def test_empty_revocation_does_not_create_audit(self):
        self.revoke(capability_ids=set())

        self.assertEqual(
            self.selected(),
            {self.capability.pk},
        )
        self.assertFalse(self.audit_entries().exists())

    def test_revocation_creates_audit_record(self):
        self.revoke()

        audit = self.audit_entries().get()

        self.assertEqual(
            audit.old_values,
            {"capability_ids": [self.capability.pk]},
        )

        self.assertEqual(
            audit.new_values,
            {
                "business_entity_id": self.business.pk,
                "capability_ids": [],
                "revoked_capability_ids": [
                    self.capability.pk,
                ],
            },
        )

    def test_audit_failure_rolls_back_revocation(self):
        with patch(
            "apps.core.administrator_capability_access.record",
            side_effect=RuntimeError("Audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.revoke()

        self.assertEqual(
            self.selected(),
            {self.capability.pk},
        )

    def test_revoked_grant_does_not_return_when_module_restored(self):
        type(self.module).objects.filter(
            pk=self.module.pk,
        ).update(enabled=False)

        self.revoke()

        type(self.module).objects.filter(
            pk=self.module.pk,
        ).update(enabled=True)

        self.assertEqual(self.selected(), set())
