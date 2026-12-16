from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.accounts.models import UserStoreAssignment
from apps.accounts.store_access import (
    accessible_stores,
    accessible_warehouses,
    assign_user_to_store,
    can_access_store,
    deactivate_store_assignment,
    primary_store,
    set_primary_store,
)
from apps.stores.models import BusinessEntity, Store, Warehouse


User = get_user_model()


class UserStoreAccessSelectorTests(TestCase):
    def setUp(self):
        self.store_one = Store.objects.create(name="Branch One", code="BR001")
        self.store_two = Store.objects.create(name="Branch Two", code="BR002")
        self.inactive_store = Store.objects.create(
            name="Inactive Branch", code="BR003", is_active=False
        )
        self.warehouse_one = Warehouse.objects.create(
            store=self.store_one, name="Main Warehouse", code="BR001-MAIN"
        )
        self.warehouse_two = Warehouse.objects.create(
            store=self.store_two, name="Main Warehouse", code="BR002-MAIN"
        )
        self.user = User.objects.create_user(
            username="multi-branch",
            email="multi-branch@example.com",
            password="test-password",
            store=self.store_one,
        )

    def test_user_can_access_multiple_explicitly_assigned_stores(self):
        UserStoreAssignment.objects.create(user=self.user, store=self.store_one)
        UserStoreAssignment.objects.create(user=self.user, store=self.store_two)

        self.assertSetEqual(
            set(accessible_stores(self.user).values_list("pk", flat=True)),
            {self.store_one.pk, self.store_two.pk},
        )
        self.assertTrue(can_access_store(self.user, self.store_two))

    def test_primary_store_requires_an_active_assignment(self):
        self.assertIsNone(primary_store(self.user))

        UserStoreAssignment.objects.create(user=self.user, store=self.store_one)
        self.assertEqual(primary_store(self.user), self.store_one)

    def test_first_assignment_becomes_primary_and_later_assignment_does_not_replace_it(self):
        assign_user_to_store(self.user, self.store_one)
        assign_user_to_store(self.user, self.store_two)

        self.user.refresh_from_db()
        self.assertEqual(self.user.store_id, self.store_one.pk)
        self.assertEqual(primary_store(self.user), self.store_one)

    def test_assignment_can_explicitly_change_primary(self):
        assign_user_to_store(self.user, self.store_one)
        assign_user_to_store(self.user, self.store_two)

        set_primary_store(self.user, self.store_two)

        self.user.refresh_from_db()
        self.assertEqual(self.user.store_id, self.store_two.pk)

    def test_cannot_select_unassigned_store_as_primary(self):
        with self.assertRaises(ValidationError):
            set_primary_store(self.user, self.store_two)

    def test_deactivating_primary_selects_another_active_assignment(self):
        assign_user_to_store(self.user, self.store_one)
        assign_user_to_store(self.user, self.store_two)

        deactivate_store_assignment(self.user, self.store_one)

        self.user.refresh_from_db()
        self.assertEqual(self.user.store_id, self.store_two.pk)
        self.assertFalse(can_access_store(self.user, self.store_one))
        self.assertEqual(primary_store(self.user), self.store_two)

    def test_deactivating_last_assignment_clears_primary(self):
        assign_user_to_store(self.user, self.store_one)

        deactivate_store_assignment(self.user, self.store_one)

        self.user.refresh_from_db()
        self.assertIsNone(self.user.store_id)
        self.assertIsNone(primary_store(self.user))

    def test_inactive_assignment_does_not_grant_access(self):
        UserStoreAssignment.objects.create(
            user=self.user, store=self.store_two, is_active=False
        )

        self.assertFalse(can_access_store(self.user, self.store_two))
        self.assertFalse(accessible_stores(self.user).filter(pk=self.store_two.pk).exists())

    def test_inactive_store_does_not_grant_access_even_with_active_assignment(self):
        UserStoreAssignment.objects.create(user=self.user, store=self.inactive_store)

        self.assertFalse(can_access_store(self.user, self.inactive_store))
        self.assertFalse(accessible_stores(self.user).filter(pk=self.inactive_store.pk).exists())

    def test_warehouse_selector_is_limited_to_assigned_stores(self):
        UserStoreAssignment.objects.create(user=self.user, store=self.store_one)

        warehouses = accessible_warehouses(self.user)
        self.assertSetEqual(
            set(warehouses.values_list("pk", flat=True)),
            {self.warehouse_one.pk},
        )

    def test_selected_store_cannot_expand_warehouse_access(self):
        UserStoreAssignment.objects.create(user=self.user, store=self.store_one)

        self.assertFalse(accessible_warehouses(self.user, self.store_two).exists())
        self.assertSetEqual(
            set(accessible_warehouses(self.user, self.store_one).values_list("pk", flat=True)),
            {self.warehouse_one.pk},
        )

    def test_user_without_assignments_has_no_store_or_warehouse_access(self):
        self.assertFalse(accessible_stores(self.user).exists())
        self.assertFalse(accessible_warehouses(self.user).exists())
        self.assertFalse(can_access_store(self.user, self.store_one))
        self.assertIsNone(primary_store(self.user))

    def test_anonymous_user_has_no_store_or_warehouse_access(self):
        user = AnonymousUser()

        self.assertFalse(accessible_stores(user).exists())
        self.assertFalse(accessible_warehouses(user).exists())
        self.assertFalse(can_access_store(user, self.store_one))
        self.assertIsNone(primary_store(user))

    def test_superuser_retains_cross_store_access_to_active_stores(self):
        admin = User.objects.create_superuser(
            username="root",
            email="root@example.com",
            password="test-password",
        )

        self.assertSetEqual(
            set(accessible_stores(admin).values_list("pk", flat=True)),
            {self.store_one.pk, self.store_two.pk},
        )
        self.assertTrue(can_access_store(admin, self.store_two))
        self.assertFalse(can_access_store(admin, self.inactive_store))

    def test_superuser_primary_store_still_requires_an_active_assignment(self):
        admin = User.objects.create_superuser(
            username="root-primary",
            email="root-primary@example.com",
            password="test-password",
            store=self.store_one,
        )

        # Platform-wide access must not satisfy the separate POS duty-location rule.
        self.assertTrue(can_access_store(admin, self.store_one))
        self.assertIsNone(primary_store(admin))

        UserStoreAssignment.objects.create(user=admin, store=self.store_one)
        self.assertEqual(primary_store(admin), self.store_one)

    def test_superuser_can_access_warehouses_across_active_stores(self):
        admin = User.objects.create_superuser(
            username="root-warehouse",
            email="root-warehouse@example.com",
            password="test-password",
        )

        self.assertSetEqual(
            set(accessible_warehouses(admin).values_list("pk", flat=True)),
            {self.warehouse_one.pk, self.warehouse_two.pk},
        )

    def test_inactive_accounts_have_no_operational_access(self):
        admin = User.objects.create_superuser(
            username="inactive-root", email="inactive-root@example.com",
            password="test-password", store=self.store_one,
        )
        for user in (self.user, admin):
            UserStoreAssignment.objects.create(user=user, store=self.store_one)
            user.is_active = False
            user.save(update_fields=["is_active"])
            with self.subTest(superuser=user.is_superuser):
                self.assertFalse(accessible_stores(user).exists())
                self.assertFalse(accessible_warehouses(user).exists())
                self.assertFalse(can_access_store(user, self.store_one))
                self.assertIsNone(primary_store(user))

    def test_inactive_business_blocks_operational_access(self):
        entity = BusinessEntity.objects.create(
            code="DISABLED", registered_name="Disabled Business", is_active=False,
        )
        self.store_one.business_entity = entity
        self.store_one.save(update_fields=["business_entity"])
        admin = User.objects.create_superuser(
            username="disabled-business-root", email="disabled-root@example.com",
            password="test-password", store=self.store_one,
        )
        for user in (self.user, admin):
            UserStoreAssignment.objects.create(user=user, store=self.store_one)
            with self.subTest(superuser=user.is_superuser):
                self.assertFalse(accessible_stores(user).filter(pk=self.store_one.pk).exists())
                self.assertFalse(can_access_store(user, self.store_one))
                self.assertFalse(accessible_warehouses(user, self.store_one).exists())
                self.assertIsNone(primary_store(user))
