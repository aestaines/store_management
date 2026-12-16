from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.accounts.models import BusinessEntityStaffMembership
from apps.stores.models import BusinessEntity


class StaffMembershipModelTests(TestCase):
    def test_memberships_are_independent_and_unique(self):
        User = get_user_model()
        owner = User.objects.create_user(username="owner", email="owner@example.com")
        staff = User.objects.create_user(username="staff", email="staff@example.com")
        a = BusinessEntity.objects.create(code="A", registered_name="A")
        b = BusinessEntity.objects.create(code="B", registered_name="B")
        first = BusinessEntityStaffMembership.objects.create(business_entity=a, user=staff, created_by=owner, role="Cashier")
        second = BusinessEntityStaffMembership.objects.create(business_entity=b, user=staff, created_by=owner, role="Store Manager")
        first.is_active = False
        first.save()
        second.refresh_from_db()
        staff.refresh_from_db()
        self.assertTrue(second.is_active)
        self.assertTrue(staff.is_active)
        with self.assertRaises(IntegrityError), transaction.atomic():
            BusinessEntityStaffMembership.objects.create(business_entity=a, user=staff, created_by=owner, role="Cashier")

    def test_elevated_role_is_rejected(self):
        User = get_user_model()
        owner = User.objects.create_user(username="owner", email="owner@example.com")
        staff = User.objects.create_user(username="staff", email="staff@example.com")
        entity = BusinessEntity.objects.create(code="A", registered_name="A")
        with self.assertRaises(IntegrityError), transaction.atomic():
            BusinessEntityStaffMembership.objects.create(business_entity=entity, user=staff, created_by=owner, role="Super Administrator")
