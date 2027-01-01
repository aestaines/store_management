from django.core.exceptions import PermissionDenied
from django.test import TestCase

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User, BusinessEntityStaffMembership, UserStoreAssignment, BusinessEntityMembership
from apps.stores.models import Store
from .business_personnel import eligible_memberships, resolve_personnel


class BusinessPersonnelTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="bp-owner", email="bp-owner@example.test")
        self.worker = User.objects.create_user(username="bp-worker", email="bp-worker@example.test")
        self.a = create_business_entity(owner=self.owner, code="BPA", registered_name="Personnel A")
        self.b = create_business_entity(owner=self.owner, code="BPB", registered_name="Personnel B")
        self.c = create_business_entity(owner=self.owner, code="BPC", registered_name="Personnel C")
        self.branch_a = Store.objects.create(name="Main A", code="BPA1", business_entity=self.a)
        self.branch_b = Store.objects.create(name="Main B", code="BPB1", business_entity=self.b)
        self.members = []
        for index, (business, branch) in enumerate(((self.a, self.branch_a), (self.b, self.branch_b))):
            self.members.append(BusinessEntityStaffMembership.objects.create(
                business_entity=business, user=self.worker, created_by=self.owner,
                employee_id=f"BP{index}", restricted_login=True, lifecycle_status="active", is_active=True))
            UserStoreAssignment.objects.update_or_create(user=self.worker, store=branch, defaults={"is_active": True})

    def test_independent_memberships(self):
        self.assertCountEqual(eligible_memberships(self.worker), self.members)
        self.assertEqual(resolve_personnel(self.worker, business_id=self.a.pk, branch_id=self.branch_a.pk), self.members[0])
        self.assertEqual(resolve_personnel(self.worker, business_id=self.b.pk, branch_id=self.branch_b.pk), self.members[1])

    def test_foreign_business_and_branch(self):
        for business, branch in ((self.a, self.branch_b), (self.b, self.branch_a), (self.c, None)):
            with self.assertRaises(PermissionDenied):
                resolve_personnel(self.worker, business_id=business.pk, branch_id=branch.pk if branch else None)

    def test_revocation_is_business_specific(self):
        self.members[0].is_active = False
        self.members[0].save(update_fields=["is_active"])
        with self.assertRaises(PermissionDenied):
            resolve_personnel(self.worker, business_id=self.a.pk)
        self.assertEqual(resolve_personnel(self.worker, business_id=self.b.pk), self.members[1])

    def test_branch_revocation(self):
        UserStoreAssignment.objects.filter(user=self.worker, store=self.branch_a).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            resolve_personnel(self.worker, business_id=self.a.pk, branch_id=self.branch_a.pk)
        self.assertEqual(resolve_personnel(self.worker, business_id=self.b.pk, branch_id=self.branch_b.pk), self.members[1])

    def test_pending_and_inactive_business(self):
        self.members[0].lifecycle_status = "pending"
        self.members[0].save(update_fields=["lifecycle_status"])
        self.b.is_active = False
        self.b.save(update_fields=["is_active"])
        self.assertFalse(eligible_memberships(self.worker).exists())

    def test_stale_inactive_user(self):
        User.objects.filter(pk=self.worker.pk).update(is_active=False)
        self.assertFalse(eligible_memberships(self.worker).exists())

    def test_mixed_administrator_identity_denied(self):
        BusinessEntityMembership.objects.create(user=self.worker, business_entity=self.c,
                                                role="administrator", is_active=True)
        self.assertFalse(eligible_memberships(self.worker).exists())
