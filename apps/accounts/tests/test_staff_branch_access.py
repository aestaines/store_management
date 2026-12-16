from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_access import register_staff_membership
from apps.accounts.staff_branch_access import assign_staff_branch, set_staff_primary_branch, deactivate_staff_branch
from apps.stores.models import Store


class StaffBranchAccessTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.root = U.objects.create_superuser(username="root", email="root@example.com", password="test")
        self.owner = U.objects.create_user(username="owner", email="owner@example.com")
        self.other = U.objects.create_user(username="other", email="other@example.com")
        self.staff = U.objects.create_user(username="staff", email="staff@example.com")
        self.a = create_business_entity(owner=self.owner, code="A", registered_name="A")
        self.b = create_business_entity(owner=self.other, code="B", registered_name="B")
        self.a1 = Store.objects.create(code="A1", name="A1", business_entity=self.a)
        self.a2 = Store.objects.create(code="A2", name="A2", business_entity=self.a)
        self.b1 = Store.objects.create(code="B1", name="B1", business_entity=self.b)
        self.membership = register_staff_membership(actor=self.root, business_entity=self.a, user=self.staff, role="Cashier", employee_id="EMP-001")

    def assign(self, branch, **kwargs):
        return assign_staff_branch(actor=self.owner, business_entity=self.a, user=self.staff, store=branch, **kwargs)

    def test_cross_business_denied(self):
        with self.assertRaises(PermissionDenied):
            self.assign(self.b1)
        with self.assertRaises(PermissionDenied):
            assign_staff_branch(actor=self.other, business_entity=self.a, user=self.staff, store=self.a1)

    def test_inactive_membership_denied(self):
        self.membership.is_active = False
        self.membership.save()
        with self.assertRaises(PermissionDenied):
            self.assign(self.a1)

    def test_primary_and_deactivation(self):
        self.assign(self.a1)
        self.assign(self.a2)
        self.assertEqual(self.staff.store_id, self.a1.pk)
        set_staff_primary_branch(actor=self.owner, business_entity=self.a, user=self.staff, store=self.a2)
        deactivate_staff_branch(actor=self.owner, business_entity=self.a, user=self.staff, store=self.a2)
        self.assertEqual(self.staff.store_id, self.a1.pk)

    def test_cross_business_primary_cannot_be_overridden(self):
        self.assign(self.a1)
        register_staff_membership(actor=self.root, business_entity=self.b, user=self.staff, role="Cashier", employee_id="EMP-001")
        assign_staff_branch(actor=self.other, business_entity=self.b, user=self.staff, store=self.b1)
        with self.assertRaises(PermissionDenied):
            set_staff_primary_branch(actor=self.other, business_entity=self.b, user=self.staff, store=self.b1)
        with self.assertRaises(ValidationError):
            deactivate_staff_branch(actor=self.owner, business_entity=self.a, user=self.staff, store=self.a1)
        self.staff.refresh_from_db()
        self.assertEqual(self.staff.store_id, self.a1.pk)

    def test_membership_deactivation_revokes_only_own_branches(self):
        from apps.accounts.staff_access import deactivate_staff_membership
        from apps.accounts.models import UserStoreAssignment
        self.assign(self.a1)
        self.assign(self.a2)
        register_staff_membership(actor=self.root, business_entity=self.b, user=self.staff, role="Cashier", employee_id="EMP-001")
        assign_staff_branch(actor=self.root, business_entity=self.b, user=self.staff, store=self.b1, make_primary=True)
        deactivate_staff_membership(actor=self.owner, business_entity=self.a, user=self.staff)
        self.staff.refresh_from_db()
        self.membership.refresh_from_db()
        self.assertFalse(self.membership.is_active)
        self.assertTrue(self.staff.is_active)
        self.assertEqual(self.staff.store_id, self.b1.pk)
        self.assertFalse(UserStoreAssignment.objects.filter(user=self.staff, store__business_entity=self.a, is_active=True).exists())
        self.assertTrue(UserStoreAssignment.objects.filter(user=self.staff, store=self.b1, is_active=True).exists())

    def test_membership_deactivation_clears_last_primary(self):
        from apps.accounts.staff_access import deactivate_staff_membership
        self.assign(self.a1)
        deactivate_staff_membership(actor=self.owner, business_entity=self.a, user=self.staff)
        self.staff.refresh_from_db()
        self.assertIsNone(self.staff.store_id)

    def test_membership_deactivation_requires_explicit_cross_business_primary_resolution(self):
        from apps.accounts.staff_access import deactivate_staff_membership
        from apps.accounts.models import UserStoreAssignment
        self.assign(self.a1)
        register_staff_membership(actor=self.root, business_entity=self.b, user=self.staff, role="Cashier", employee_id="EMP-001")
        assign_staff_branch(actor=self.other, business_entity=self.b, user=self.staff, store=self.b1)
        with self.assertRaises(ValidationError):
            deactivate_staff_membership(actor=self.owner, business_entity=self.a, user=self.staff)
        self.membership.refresh_from_db()
        self.assertTrue(self.membership.is_active)
        self.assertTrue(UserStoreAssignment.objects.filter(user=self.staff, store=self.a1, is_active=True).exists())
