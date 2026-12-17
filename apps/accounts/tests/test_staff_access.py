from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_access import register_staff_membership, change_staff_role, deactivate_staff_membership
from apps.audit_logs.models import AuditLog


class StaffAccessTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.root = User.objects.create_superuser(username="root", email="root@example.com", password="test-password")
        self.owner = User.objects.create_user(username="owner", email="owner@example.com")
        self.other = User.objects.create_user(username="other", email="other@example.com")
        self.staff = User.objects.create_user(username="staff", email="staff@example.com")
        self.a = create_business_entity(owner=self.owner, code="A", registered_name="A")
        self.b = create_business_entity(owner=self.other, code="B", registered_name="B")

    def register(self, entity):
        return register_staff_membership(actor=self.root, business_entity=entity, user=self.staff, role="Cashier", employee_id="EMP-001")

    def test_owner_cannot_link_arbitrary_existing_identity(self):
        with self.assertRaises(PermissionDenied):
            register_staff_membership(actor=self.owner, business_entity=self.a, user=self.staff, role="Cashier", employee_id="EMP-001")

    def test_cross_business_changes_denied(self):
        membership = self.register(self.b)
        with self.assertRaises(PermissionDenied):
            change_staff_role(actor=self.owner, business_entity=self.b, user=self.staff, role="Store Manager")
        with self.assertRaises(PermissionDenied):
            deactivate_staff_membership(actor=self.owner, business_entity=self.b, user=self.staff)
        membership.refresh_from_db()
        self.assertTrue(membership.is_active)
        self.assertEqual(membership.role, "Cashier")

    def test_owner_changes_only_own_membership_and_audits(self):
        a = self.register(self.a)
        b = self.register(self.b)
        change_staff_role(actor=self.owner, business_entity=self.a, user=self.staff, role="Store Manager")
        deactivate_staff_membership(actor=self.owner, business_entity=self.a, user=self.staff)
        a.refresh_from_db()
        b.refresh_from_db()
        self.staff.refresh_from_db()
        self.assertEqual(a.role, "Store Manager")
        self.assertFalse(a.is_active)
        self.assertEqual(a.lifecycle_status, "inactive")
        self.assertTrue(b.is_active)
        self.assertEqual(b.role, "Cashier")
        self.assertTrue(self.staff.is_active)
        self.assertFalse(self.staff.groups.exists())
        self.assertTrue(AuditLog.objects.filter(module="accounts", message="Business staff role changed.").exists())
        self.assertTrue(AuditLog.objects.filter(module="accounts", message="Business staff membership deactivated.").exists())

    def test_elevated_role_rejected(self):
        self.register(self.a)
        with self.assertRaises(ValidationError):
            change_staff_role(actor=self.owner, business_entity=self.a, user=self.staff, role="Store Owner")

    def test_employee_id_required_and_scoped(self):
        with self.assertRaises(ValidationError):
            register_staff_membership(actor=self.root, business_entity=self.a, user=self.staff, role="Cashier", employee_id=" ")
        a = self.register(self.a)
        b = self.register(self.b)
        self.assertEqual(a.employee_id, b.employee_id)
        with self.assertRaises(ValidationError):
            register_staff_membership(actor=self.root, business_entity=self.a, user=self.other, role="Store Manager", employee_id=" emp-001 ")

    def test_retired_id_rejected_when_linking(self):
        from apps.accounts.personnel_edit import change_employee_id
        self.register(self.a)
        change_employee_id(actor=self.owner, business_entity=self.a, user=self.staff, employee_id="EMP-002")
        with self.assertRaises(ValidationError):
            register_staff_membership(actor=self.root, business_entity=self.a, user=self.other, role="Cashier", employee_id="emp-001")

    def test_inactive_membership_cannot_change_role_even_with_unusable_password(self):
        membership = self.register(self.a)
        deactivate_staff_membership(actor=self.owner, business_entity=self.a, user=self.staff)
        self.staff.is_active = False
        self.staff.set_unusable_password()
        self.staff.save()
        with self.assertRaises(ValidationError):
            change_staff_role(actor=self.owner, business_entity=self.a, user=self.staff, role="Store Manager")
        membership.refresh_from_db()
        self.assertEqual(membership.role, "Cashier")

    def test_personnel_permission_alone_cannot_change_existing_role(self):
        from apps.accounts.business_access import add_business_administrator
        from apps.accounts.business_permission_service import replace_business_permissions
        from django.urls import reverse
        membership = self.register(self.a)
        admin = add_business_administrator(actor=self.owner, business_entity=self.a, user=self.other)
        replace_business_permissions(actor=self.owner, business_entity=self.a, membership_id=admin.pk, codes=["personnel.manage"])
        with self.assertRaises(PermissionDenied):
            change_staff_role(actor=self.other, business_entity=self.a, user=self.staff, role="Store Manager")
        self.client.force_login(self.other)
        url = reverse("accounts:personnel_edit", args=[membership.pk])
        self.assertNotContains(self.client.get(url), 'name="role"')
        self.assertEqual(self.client.post(url, {"employee_id": "EMP-002", "role": "Store Manager"}).status_code, 403)
        membership.refresh_from_db()
        self.assertEqual(membership.employee_id, "EMP-001")
        self.assertEqual(membership.role, "Cashier")
