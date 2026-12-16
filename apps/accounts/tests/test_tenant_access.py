from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.accounts.models import BusinessEntityStaffMembership, UserStoreAssignment
from apps.accounts.tenant_access import tenant_stores, tenant_primary_store, tenant_warehouses
from apps.stores.models import BusinessEntity, Store, Warehouse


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

    def test_warehouse_scope_cannot_be_expanded_by_selected_branch(self):
        User = get_user_model()
        user = User.objects.create_user(username="warehouse-worker", email="warehouse@example.com")
        actor = User.objects.create_superuser(username="warehouse-root", email="warehouse-root@example.com", password="test")
        entity = BusinessEntity.objects.create(code="W1", registered_name="Warehouse Business")
        other = BusinessEntity.objects.create(code="W2", registered_name="Other Business")
        branch = Store.objects.create(code="W1B", name="Own Branch", business_entity=entity)
        foreign = Store.objects.create(code="W2B", name="Foreign Branch", business_entity=other)
        own = Warehouse.objects.create(store=branch, name="Main", code="W1-MAIN")
        Warehouse.objects.create(store=branch, name="Inactive", code="W1-OFF", is_active=False)
        Warehouse.objects.create(store=foreign, name="Foreign", code="W2-MAIN")
        for store in (branch, foreign):
            UserStoreAssignment.objects.create(user=user, store=store)
        BusinessEntityStaffMembership.objects.create(
            user=user, business_entity=entity, created_by=actor,
            role="Inventory Staff", employee_id="W1", is_active=True, lifecycle_status="active",
        )
        self.assertEqual(list(tenant_warehouses(user)), [own])
        self.assertEqual(list(tenant_warehouses(user, branch)), [own])
        self.assertFalse(tenant_warehouses(user, foreign).exists())
