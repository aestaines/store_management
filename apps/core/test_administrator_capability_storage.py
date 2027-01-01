from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from apps.accounts.models import BusinessEntityMembership, User
from apps.core.models import AdministratorCapabilityGrant
from apps.core import test_action_authorization as fixtures


class AdministratorCapabilityStorageTests(TestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.ActionAuthorizationTests.setUp(self)

        self.delegate = User.objects.create_user(
            username="capability_delegate",
            email="capability-delegate@example.com",
            password="Test-Password-2026!",
        )

        self.membership = BusinessEntityMembership.objects.create(
            business_entity=self.business,
            user=self.delegate,
            role=BusinessEntityMembership.Role.ADMINISTRATOR,
            is_active=True,
        )

        self.other_membership = BusinessEntityMembership.objects.create(
            business_entity=self.other,
            user=self.delegate,
            role=BusinessEntityMembership.Role.ADMINISTRATOR,
            is_active=True,
        )

    def create_grant(self, membership=None, capability=None):
        return AdministratorCapabilityGrant.objects.create(
            membership=membership or self.membership,
            capability=capability or self.capability,
        )

    def test_no_implicit_grants(self):
        self.assertFalse(
            AdministratorCapabilityGrant.objects.exists()
        )

    def test_explicit_grant_storage(self):
        grant = self.create_grant()

        self.assertEqual(
            grant.membership_id,
            self.membership.pk,
        )
        self.assertEqual(
            grant.capability_id,
            self.capability.pk,
        )

    def test_membership_reverse_relationship(self):
        grant = self.create_grant()

        self.assertEqual(
            self.membership.capability_grants.get(),
            grant,
        )

    def test_capability_reverse_relationship(self):
        grant = self.create_grant()

        self.assertEqual(
            self.capability.administrator_grants.get(),
            grant,
        )

    def test_multiple_capabilities_per_administrator(self):
        self.create_grant()
        self.create_grant(capability=self.adjust)

        self.assertEqual(
            self.membership.capability_grants.count(),
            2,
        )

    def test_same_account_has_independent_business_grants(self):
        self.create_grant()

        self.assertFalse(
            self.other_membership.capability_grants.exists()
        )

        self.create_grant(
            membership=self.other_membership,
        )

        self.assertEqual(
            AdministratorCapabilityGrant.objects.count(),
            2,
        )

    def test_duplicate_grant_rejected_by_model(self):
        self.create_grant()

        with self.assertRaises(ValidationError):
            self.create_grant()

    def test_duplicate_grant_rejected_by_database(self):
        self.create_grant()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                AdministratorCapabilityGrant.objects.bulk_create([
                    AdministratorCapabilityGrant(
                        membership=self.membership,
                        capability=self.capability,
                    )
                ])

    def test_owner_membership_rejected(self):
        owner_membership = BusinessEntityMembership.objects.get(
            business_entity=self.business,
            user=self.owner,
        )

        with self.assertRaises(ValidationError):
            self.create_grant(
                membership=owner_membership,
            )

    def test_grant_membership_identity_is_immutable(self):
        grant = self.create_grant()

        grant.membership = self.other_membership

        with self.assertRaises(ValidationError):
            grant.save()

        grant.refresh_from_db()

        self.assertEqual(
            grant.membership_id,
            self.membership.pk,
        )

    def test_grant_capability_identity_is_immutable(self):
        grant = self.create_grant()

        grant.capability = self.adjust

        with self.assertRaises(ValidationError):
            grant.save()

        grant.refresh_from_db()

        self.assertEqual(
            grant.capability_id,
            self.capability.pk,
        )

    def test_membership_deletion_removes_grants(self):
        grant = self.create_grant()
        grant_id = grant.pk

        self.membership.delete()

        self.assertFalse(
            AdministratorCapabilityGrant.objects.filter(
                pk=grant_id,
            ).exists()
        )

    def test_membership_deletion_preserves_other_business_grants(self):
        self.create_grant()

        other_grant = self.create_grant(
            membership=self.other_membership,
        )

        self.membership.delete()

        self.assertTrue(
            AdministratorCapabilityGrant.objects.filter(
                pk=other_grant.pk,
            ).exists()
        )

    def test_capability_deletion_is_protected(self):
        self.create_grant(capability=self.adjust)

        with self.assertRaises(ProtectedError):
            self.adjust.delete()

    def test_explicit_revocation(self):
        grant = self.create_grant()
        grant.delete()

        self.assertFalse(
            self.membership.capability_grants.exists()
        )

    def test_revocation_preserves_other_capabilities(self):
        grant = self.create_grant()

        other_grant = self.create_grant(
            capability=self.adjust,
        )

        grant.delete()

        self.assertTrue(
            AdministratorCapabilityGrant.objects.filter(
                pk=other_grant.pk,
            ).exists()
        )

    def test_grant_timestamps(self):
        grant = self.create_grant()

        self.assertIsNotNone(grant.created_at)
        self.assertIsNotNone(grant.updated_at)

    def test_no_automatic_django_permissions(self):
        self.assertEqual(
            AdministratorCapabilityGrant._meta.default_permissions,
            (),
        )

    def test_granular_grant_does_not_create_legacy_grant(self):
        self.create_grant()

        self.assertFalse(
            self.membership.permission_grants.exists()
        )

    def test_granular_grant_does_not_create_page_grant(self):
        self.create_grant()

        self.assertFalse(
            self.membership.page_grants.exists()
        )
