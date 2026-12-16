from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.accounts.models import BusinessEntityStaffMembership, UserStoreAssignment
from apps.accounts.tenant_access import tenant_stores, tenant_primary_store
from apps.stores.models import BusinessEntity, Store


class TenantAccessTests(TestCase):
    def test_assignment_requires_active_membership_in_same_business(self):
        User = get_user_model()
        user = User.objects.create_user(username="tenant-worker", email="worker@example.com")
        actor = User.objects.create_superuser(username="tenant-root", email="root@example.com", password="test")
        first = BusinessEntity.objects.create(code="T1", registered_name="First")
        second = BusinessEntity.objects.create(code="T2", registered_name="Second")
        branch = Store.objects.create(code="T1B", name="First Branch", business_entity=first)
        foreign = Store.objects.create(code="T2B", name="Second Branch", business_entity=second)
        legacy = Store.objects.create(code="LEG", name="Legacy")
        for store in (branch, foreign, legacy):
            UserStoreAssignment.objects.create(user=user, store=store)
        user.store = branch
        user.save(update_fields=["store"])
        self.assertFalse(tenant_stores(user).exists())
        membership = BusinessEntityStaffMembership.objects.create(
            user=user, business_entity=first, created_by=actor,
            role="Cashier", employee_id="E1", is_active=True, lifecycle_status="active",
        )
        self.assertEqual(list(tenant_stores(user)), [branch])
        self.assertEqual(tenant_primary_store(user), branch)
        membership.lifecycle_status = "pending"
        membership.save(update_fields=["lifecycle_status"])
        self.assertFalse(tenant_stores(user).exists())
        self.assertIsNone(tenant_primary_store(user))
        membership.lifecycle_status = "active"
        membership.is_active = False
        membership.save(update_fields=["lifecycle_status", "is_active"])
        self.assertFalse(tenant_stores(user).exists())
        self.assertSetEqual(set(tenant_stores(actor)), {branch, foreign})
