from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.accounts.business_access import (
    add_business_administrator,
    business_entities_for_user,
    can_administer_business_entity,
    claim_existing_business_entity,
    create_business_entity,
    deactivate_business_membership,
    transfer_business_ownership,
)
from apps.accounts.models import BusinessEntityMembership
from apps.audit_logs.models import AuditLog
from apps.stores.models import BusinessEntity


User = get_user_model()


class BusinessEntityMembershipTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="business-owner", email="owner@example.com", password="test-password"
        )
        self.admin = User.objects.create_user(
            username="business-admin", email="admin@example.com", password="test-password"
        )
        self.employee = User.objects.create_user(
            username="business-employee", email="employee@example.com", password="test-password"
        )
        self.outsider = User.objects.create_user(
            username="business-outsider", email="outsider@example.com", password="test-password"
        )
        self.platform_admin = User.objects.create_superuser(
            username="platform-admin", email="platform@example.com", password="test-password"
        )

    def create_entity(self, *, owner=None, code="BIZ001", registered_name="Business One"):
        return create_business_entity(
            owner=owner or self.owner,
            code=code,
            registered_name=registered_name,
        )

    def test_business_creation_sets_primary_owner_and_active_owner_membership(self):
        entity = self.create_entity()

        self.assertEqual(entity.primary_owner, self.owner)
        membership = BusinessEntityMembership.objects.get(
            business_entity=entity, user=self.owner
        )
        self.assertEqual(membership.role, BusinessEntityMembership.Role.OWNER)
        self.assertTrue(membership.is_active)
        self.assertTrue(can_administer_business_entity(self.owner, entity))

    def test_existing_business_is_not_automatically_claimed(self):
        entity = BusinessEntity.objects.create(
            code="LEGACY01",
            registered_name="Legacy Business",
        )

        self.assertIsNone(entity.primary_owner)
        self.assertFalse(can_administer_business_entity(self.owner, entity))
        self.assertFalse(business_entities_for_user(self.owner).filter(pk=entity.pk).exists())

    def test_platform_superuser_can_explicitly_claim_an_unowned_existing_business(self):
        entity = BusinessEntity.objects.create(
            code="CLAIM001",
            registered_name="Claimable Legacy Business",
        )

        claimed = claim_existing_business_entity(
            actor=self.platform_admin,
            business_entity=entity,
            owner=self.owner,
        )

        claimed.refresh_from_db()
        membership = BusinessEntityMembership.objects.get(
            business_entity=claimed,
            user=self.owner,
        )
        self.assertEqual(claimed.primary_owner_id, self.owner.pk)
        self.assertEqual(membership.role, BusinessEntityMembership.Role.OWNER)
        self.assertTrue(membership.is_active)
        self.assertTrue(can_administer_business_entity(self.owner, claimed))
        self.assertTrue(AuditLog.objects.filter(
            module="stores",
            action="update",
            record_id=str(claimed.pk),
            message="Existing business explicitly claimed and assigned to its primary owner.",
        ).exists())

    def test_non_superuser_cannot_claim_an_existing_business(self):
        entity = BusinessEntity.objects.create(
            code="CLAIM002",
            registered_name="Unclaimed Legacy Business",
        )

        with self.assertRaises(PermissionDenied):
            claim_existing_business_entity(
                actor=self.owner,
                business_entity=entity,
                owner=self.owner,
            )

        entity.refresh_from_db()
        self.assertIsNone(entity.primary_owner_id)
        self.assertFalse(BusinessEntityMembership.objects.filter(business_entity=entity).exists())

    def test_existing_business_cannot_be_claimed_twice(self):
        entity = BusinessEntity.objects.create(
            code="CLAIM003",
            registered_name="Already Claimed Business",
            primary_owner=self.owner,
        )

        with self.assertRaises(ValidationError):
            claim_existing_business_entity(
                actor=self.platform_admin,
                business_entity=entity,
                owner=self.admin,
            )

        entity.refresh_from_db()
        self.assertEqual(entity.primary_owner_id, self.owner.pk)

    def test_inactive_user_cannot_be_selected_as_legacy_business_owner(self):
        entity = BusinessEntity.objects.create(
            code="CLAIM004",
            registered_name="Inactive Owner Business",
        )
        self.admin.is_active = False
        self.admin.save(update_fields=["is_active"])

        with self.assertRaises(ValidationError):
            claim_existing_business_entity(
                actor=self.platform_admin,
                business_entity=entity,
                owner=self.admin,
            )

        entity.refresh_from_db()
        self.assertIsNone(entity.primary_owner_id)

    def test_inactive_platform_superuser_cannot_claim_an_existing_business(self):
        entity = BusinessEntity.objects.create(
            code="CLAIM005",
            registered_name="Inactive Platform Admin Business",
        )
        self.platform_admin.is_active = False
        self.platform_admin.save(update_fields=["is_active"])

        with self.assertRaises(PermissionDenied):
            claim_existing_business_entity(
                actor=self.platform_admin,
                business_entity=entity,
                owner=self.owner,
            )

        entity.refresh_from_db()
        self.assertIsNone(entity.primary_owner_id)

    def test_one_user_can_own_multiple_business_entities(self):
        first = self.create_entity(code="BIZ001")
        second = self.create_entity(code="BIZ002", registered_name="Business Two")

        self.assertEqual(first.primary_owner_id, self.owner.pk)
        self.assertEqual(second.primary_owner_id, self.owner.pk)
        self.assertEqual(business_entities_for_user(self.owner).count(), 2)

    def test_add_administrator_grants_access_only_to_selected_business(self):
        entity = self.create_entity()
        other = self.create_entity(code="BIZ002", registered_name="Business Two")

        membership = add_business_administrator(
            actor=self.owner, business_entity=entity, user=self.admin
        )

        self.assertEqual(membership.role, BusinessEntityMembership.Role.ADMINISTRATOR)
        self.assertTrue(can_administer_business_entity(self.admin, entity))
        self.assertFalse(can_administer_business_entity(self.admin, other))
        self.assertSetEqual(
            set(business_entities_for_user(self.admin).values_list("pk", flat=True)),
            {entity.pk},
        )

    def test_non_member_cannot_add_administrator(self):
        entity = self.create_entity()

        with self.assertRaises(PermissionDenied):
            add_business_administrator(
                actor=self.outsider, business_entity=entity, user=self.admin
            )

        self.assertFalse(
            BusinessEntityMembership.objects.filter(
                business_entity=entity, user=self.admin
            ).exists()
        )

    def test_deactivating_membership_removes_business_access(self):
        entity = self.create_entity()
        add_business_administrator(actor=self.owner, business_entity=entity, user=self.admin)

        membership = deactivate_business_membership(
            actor=self.owner, business_entity=entity, user=self.admin
        )

        self.assertFalse(membership.is_active)
        self.assertFalse(can_administer_business_entity(self.admin, entity))
        self.assertFalse(business_entities_for_user(self.admin).filter(pk=entity.pk).exists())

    def test_primary_owner_membership_cannot_be_deactivated(self):
        entity = self.create_entity()

        with self.assertRaises(ValidationError):
            deactivate_business_membership(
                actor=self.owner, business_entity=entity, user=self.owner
            )

        self.assertTrue(
            BusinessEntityMembership.objects.get(
                business_entity=entity, user=self.owner
            ).is_active
        )

    def test_ownership_transfer_retains_former_owner_as_administrator(self):
        entity = self.create_entity()
        add_business_administrator(actor=self.owner, business_entity=entity, user=self.admin)

        transfer_business_ownership(
            actor=self.owner, business_entity=entity, new_owner=self.admin
        )

        entity.refresh_from_db()
        self.assertEqual(entity.primary_owner_id, self.admin.pk)
        self.assertEqual(
            BusinessEntityMembership.objects.get(business_entity=entity, user=self.admin).role,
            BusinessEntityMembership.Role.OWNER,
        )
        former_owner_membership = BusinessEntityMembership.objects.get(
            business_entity=entity, user=self.owner
        )
        self.assertEqual(
            former_owner_membership.role,
            BusinessEntityMembership.Role.ADMINISTRATOR,
        )
        self.assertTrue(former_owner_membership.is_active)

    def test_only_primary_owner_or_superuser_can_transfer_ownership(self):
        entity = self.create_entity()
        add_business_administrator(actor=self.owner, business_entity=entity, user=self.admin)

        with self.assertRaises(PermissionDenied):
            transfer_business_ownership(
                actor=self.admin, business_entity=entity, new_owner=self.employee
            )

        entity.refresh_from_db()
        self.assertEqual(entity.primary_owner_id, self.owner.pk)

    def test_inactive_business_does_not_grant_membership_access(self):
        entity = self.create_entity()
        BusinessEntity.objects.filter(pk=entity.pk).update(is_active=False)

        self.assertFalse(can_administer_business_entity(self.owner, entity))
        self.assertFalse(business_entities_for_user(self.owner).filter(pk=entity.pk).exists())

    def test_inactive_user_cannot_be_added_as_administrator(self):
        entity = self.create_entity()
        self.admin.is_active = False
        self.admin.save(update_fields=["is_active"])

        with self.assertRaises(ValidationError):
            add_business_administrator(
                actor=self.owner, business_entity=entity, user=self.admin
            )

    def test_inactive_user_cannot_access_business_membership(self):
        entity = self.create_entity()
        self.owner.is_active = False
        self.owner.save(update_fields=["is_active"])

        self.assertFalse(can_administer_business_entity(self.owner, entity))
        self.assertFalse(business_entities_for_user(self.owner).filter(pk=entity.pk).exists())

    def test_inactive_superuser_cannot_access_business_membership(self):
        platform_admin = User.objects.create_superuser(
            username="inactive-platform-admin",
            email="inactive-platform@example.com",
            password="test-password",
        )
        entity = self.create_entity()
        platform_admin.is_active = False
        platform_admin.save(update_fields=["is_active"])

        self.assertFalse(can_administer_business_entity(platform_admin, entity))
        self.assertFalse(business_entities_for_user(platform_admin).filter(pk=entity.pk).exists())

    def test_delegated_administrator_cannot_grant_or_revoke_memberships(self):
        entity = self.create_entity()
        add_business_administrator(actor=self.owner, business_entity=entity, user=self.admin)
        add_business_administrator(actor=self.platform_admin, business_entity=entity, user=self.employee)
        with self.assertRaises(PermissionDenied):
            add_business_administrator(actor=self.admin, business_entity=entity, user=self.outsider)
        with self.assertRaises(PermissionDenied):
            deactivate_business_membership(actor=self.admin, business_entity=entity, user=self.employee)
        self.assertFalse(BusinessEntityMembership.objects.filter(business_entity=entity, user=self.outsider).exists())
        self.assertTrue(can_administer_business_entity(self.employee, entity))
        self.assertTrue(can_administer_business_entity(self.admin, entity))
        deactivate_business_membership(actor=self.platform_admin, business_entity=entity, user=self.employee)
        self.assertFalse(can_administer_business_entity(self.employee, entity))
