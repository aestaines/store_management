from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.test import TestCase

from apps.accounts.business_access import (
    add_business_administrator,
    claim_existing_business_entity,
    deactivate_business_membership,
    remove_business_administrator,
    transfer_business_ownership,
)
from apps.accounts.models import BusinessEntityMembership
from apps.audit_logs.models import AuditLog
from apps.core import test_administrator_capability_storage as fixtures
from apps.core.models import AdministratorCapabilityGrant


class AdministratorCapabilityLifecycleTests(TestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.AdministratorCapabilityStorageTests.setUp(self)

    def create_grant(self, membership=None):
        return AdministratorCapabilityGrant.objects.create(
            membership=membership or self.membership,
            capability=self.capability,
        )

    def deactivate(self, **kwargs):
        values = {
            "actor": self.owner,
            "business_entity": self.business,
            "user": self.delegate,
        }
        values.update(kwargs)
        return deactivate_business_membership(**values)

    def appoint(self):
        return add_business_administrator(
            actor=self.owner,
            business_entity=self.business,
            user=self.delegate,
        )

    def transfer(self):
        return transfer_business_ownership(
            actor=self.owner,
            business_entity=self.business,
            new_owner=self.delegate,
        )

    def grant_ids(self, membership=None):
        member = membership or self.membership
        return set(
            member.capability_grants.values_list(
                "capability_id",
                flat=True,
            )
        )

    def test_deactivation_revokes_capability_grants(self):
        self.create_grant()

        self.deactivate()

        self.membership.refresh_from_db()

        self.assertFalse(self.membership.is_active)
        self.assertEqual(self.grant_ids(), set())

    def test_deactivation_preserves_other_business_grants(self):
        self.create_grant()
        self.create_grant(self.other_membership)

        self.deactivate()

        self.assertEqual(self.grant_ids(), set())
        self.assertEqual(
            self.grant_ids(self.other_membership),
            {self.capability.pk},
        )

    def test_reappointment_does_not_restore_revoked_grants(self):
        self.create_grant()
        self.deactivate()

        member = self.appoint()

        self.assertTrue(member.is_active)
        self.assertEqual(self.grant_ids(member), set())

    def test_reactivation_clears_historical_grants(self):
        self.create_grant()

        self.membership.is_active = False
        self.membership.save()

        member = self.appoint()

        self.assertTrue(member.is_active)
        self.assertEqual(self.grant_ids(member), set())

    def test_repeated_active_appointment_preserves_grants(self):
        self.create_grant()

        member = self.appoint()

        self.assertEqual(
            self.grant_ids(member),
            {self.capability.pk},
        )

    def test_removal_clears_historical_grants(self):
        grant = self.create_grant()
        grant_id = grant.pk

        self.membership.is_active = False
        self.membership.save()

        remove_business_administrator(
            actor=self.owner,
            business_entity=self.business,
            user=self.delegate,
        )

        self.assertFalse(
            AdministratorCapabilityGrant.objects.filter(
                pk=grant_id,
            ).exists()
        )

        self.assertFalse(
            BusinessEntityMembership.objects.filter(
                pk=self.membership.pk,
            ).exists()
        )

        self.delegate.refresh_from_db()

    def test_ownership_transfer_clears_incoming_owner_grants(self):
        self.create_grant()

        self.transfer()

        self.membership.refresh_from_db()

        self.assertEqual(
            self.membership.role,
            BusinessEntityMembership.Role.OWNER,
        )
        self.assertEqual(self.grant_ids(), set())

    def test_former_owner_starts_without_historical_grants(self):
        owner_membership = BusinessEntityMembership.objects.get(
            business_entity=self.business,
            user=self.owner,
        )

        # Simulate historical data written outside model validation.
        AdministratorCapabilityGrant.objects.bulk_create([
            AdministratorCapabilityGrant(
                membership=owner_membership,
                capability=self.capability,
            )
        ])

        self.transfer()

        owner_membership.refresh_from_db()

        self.assertEqual(
            owner_membership.role,
            BusinessEntityMembership.Role.ADMINISTRATOR,
        )
        self.assertEqual(
            self.grant_ids(owner_membership),
            set(),
        )

    def test_ownership_transfer_preserves_other_business_grants(self):
        self.create_grant()
        self.create_grant(self.other_membership)

        self.transfer()

        self.assertEqual(self.grant_ids(), set())
        self.assertEqual(
            self.grant_ids(self.other_membership),
            {self.capability.pk},
        )

    def test_legacy_ownership_claim_clears_historical_grants(self):
        self.create_grant()

        BusinessEntityMembership.objects.filter(
            business_entity=self.business,
            role=BusinessEntityMembership.Role.OWNER,
        ).delete()

        type(self.business).objects.filter(
            pk=self.business.pk,
        ).update(primary_owner=None)

        claim_existing_business_entity(
            actor=self.platform,
            business_entity=self.business.pk,
            owner=self.delegate,
        )

        self.membership.refresh_from_db()

        self.assertEqual(
            self.membership.role,
            BusinessEntityMembership.Role.OWNER,
        )
        self.assertEqual(self.grant_ids(), set())

    def test_administrator_cannot_deactivate_own_membership(self):
        self.create_grant()

        with self.assertRaises(PermissionDenied):
            self.deactivate(actor=self.delegate)

        self.assertEqual(
            self.grant_ids(),
            {self.capability.pk},
        )

    def test_deactivation_records_capability_revocation(self):
        self.create_grant()

        self.deactivate()

        audit = AuditLog.objects.get(
            module="accounts",
            record_type=self.membership._meta.label,
            record_id=str(self.membership.pk),
            message="Delegated permissions cleared on administrator removal.",
        )

        self.assertEqual(
            audit.old_values,
            {"capability_ids": [self.capability.pk]},
        )
        self.assertEqual(
            audit.new_values,
            {
                "capability_ids": [],
                "business_entity_id": self.business.pk,
            },
        )

    def test_audit_failure_rolls_back_deactivation(self):
        self.create_grant()

        with patch(
            "apps.accounts.business_access.record",
            side_effect=RuntimeError("Audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.deactivate()

        self.membership.refresh_from_db()

        self.assertTrue(self.membership.is_active)
        self.assertEqual(
            self.grant_ids(),
            {self.capability.pk},
        )

    def test_audit_failure_rolls_back_ownership_transfer(self):
        self.create_grant()

        with patch(
            "apps.accounts.business_access.record",
            side_effect=RuntimeError("Audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.transfer()

        self.business.refresh_from_db()
        self.membership.refresh_from_db()

        self.assertEqual(
            self.business.primary_owner_id,
            self.owner.pk,
        )
        self.assertEqual(
            self.membership.role,
            BusinessEntityMembership.Role.ADMINISTRATOR,
        )
        self.assertEqual(
            self.grant_ids(),
            {self.capability.pk},
        )

    def test_audit_failure_rolls_back_reactivation(self):
        self.create_grant()

        self.membership.is_active = False
        self.membership.save()

        with patch(
            "apps.accounts.business_access.record",
            side_effect=RuntimeError("Audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.appoint()

        self.membership.refresh_from_db()

        self.assertFalse(self.membership.is_active)
        self.assertEqual(
            self.grant_ids(),
            {self.capability.pk},
        )
