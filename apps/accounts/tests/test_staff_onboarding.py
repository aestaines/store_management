from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.models import BusinessEntityStaffMembership


class StaffOnboardingTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user(username="owner", email="owner@example.com")
        self.other = U.objects.create_user(username="other", email="other@example.com")
        self.entity = create_business_entity(owner=self.owner, code="A", registered_name="A")

    def provision(self, **overrides):
        args = dict(actor=self.owner, business_entity=self.entity, username="staff",
                    email="staff@example.com", role="Cashier", employee_id="EMP-001")
        args.update(overrides)
        return provision_staff_account(**args)

    def test_pending_identity_has_no_operational_privileges(self):
        membership = self.provision()
        user = membership.user
        self.assertEqual(membership.created_by, self.owner)
        self.assertEqual(membership.business_entity, self.entity)
        self.assertFalse(membership.is_active)
        self.assertEqual(membership.lifecycle_status, "pending")
        self.assertFalse(user.is_active)
        self.assertFalse(user.has_usable_password())
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.groups.exists())
        self.assertIsNone(user.store_id)

    def test_unauthorized_actor_and_elevated_role_denied(self):
        with self.assertRaises(PermissionDenied):
            self.provision(actor=self.other)
        with self.assertRaises(ValidationError):
            self.provision(role="Store Owner")
        self.assertFalse(BusinessEntityStaffMembership.objects.exists())

    def test_existing_identity_not_linked(self):
        with self.assertRaises(ValidationError):
            self.provision(email="OTHER@example.com")
        self.other.refresh_from_db()
        self.assertTrue(self.other.is_active)
        self.assertFalse(BusinessEntityStaffMembership.objects.exists())

    def test_employee_id_required_and_unique(self):
        membership = self.provision(employee_id=" emp-001 ")
        self.assertEqual(membership.employee_id, "EMP-001")
        with self.assertRaises(ValidationError):
            self.provision(username="new", email="new@example.com", employee_id="emp-001")
        with self.assertRaises(ValidationError):
            self.provision(username="new", email="new@example.com", employee_id=" ")
        self.assertFalse(type(self.owner).objects.filter(username="new").exists())
