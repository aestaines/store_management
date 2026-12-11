from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.urls import reverse

from apps.promotions import views

from django.test import TestCase

import datetime as dt
from decimal import Decimal

from django.test import TestCase

from apps.core.factories import make_product, make_store

from .models import Promotion
from .services import get_best_promotion

from apps.promotions.forms import PromotionForm


D = Decimal


class PromotionCalculationTests(TestCase):

    def setUp(self):
        self.store, self.warehouse = make_store(code="PROMO1")
        self.other_store, self.other_warehouse = make_store(code="PROMO2")

        self.item = make_product(
            "Test Shampoo",
            price="100.00",
            tax="exempt",
        )

        self.today = dt.date.today()

    def create_promotion(
        self,
        name="Test Promotion",
        discount_type="percent",
        discount_value="20",
        starts_on=None,
        ends_on=None,
        stores=None,
        is_active=True,
    ):
        promotion = Promotion.objects.create(
            name=name,
            discount_type=discount_type,
            discount_value=D(discount_value),
            starts_on=starts_on or self.today,
            ends_on=ends_on or self.today + dt.timedelta(days=7),
            is_active=is_active,
        )

        promotion.products.add(self.item.product)

        if stores is not None:
            promotion.stores.set(stores)

        return promotion

    def calculate(self, store=None, price="100.00"):
        return get_best_promotion(
            variant=self.item,
            store=store or self.store,
            unit_price=D(price),
            on_date=self.today,
        )

    def test_global_promotion_applies_to_every_store(self):
        self.create_promotion()

        result = self.calculate()

        self.assertIsNotNone(result)
        self.assertEqual(result["discount"], D("20.00"))
        self.assertEqual(result["final_price"], D("80.00"))

        other_result = self.calculate(store=self.other_store)

        self.assertIsNotNone(other_result)
        self.assertEqual(other_result["final_price"], D("80.00"))

    def test_store_specific_promotion_only_applies_to_selected_store(self):
        self.create_promotion(stores=[self.store])

        result = self.calculate()
        other_result = self.calculate(store=self.other_store)

        self.assertIsNotNone(result)
        self.assertEqual(result["final_price"], D("80.00"))
        self.assertIsNone(other_result)

    def test_percentage_discount_calculation(self):
        self.create_promotion(
            discount_type="percent",
            discount_value="20",
        )

        result = self.calculate()

        self.assertEqual(result["original_price"], D("100.00"))
        self.assertEqual(result["discount"], D("20.00"))
        self.assertEqual(result["final_price"], D("80.00"))

    def test_fixed_amount_discount_calculation(self):
        self.create_promotion(
            discount_type="amount",
            discount_value="15",
        )

        result = self.calculate()

        self.assertEqual(result["discount"], D("15.00"))
        self.assertEqual(result["final_price"], D("85.00"))

    def test_expired_promotion_is_ignored(self):
        self.create_promotion(
            starts_on=self.today - dt.timedelta(days=10),
            ends_on=self.today - dt.timedelta(days=1),
        )

        self.assertIsNone(self.calculate())

    def test_future_promotion_is_ignored(self):
        self.create_promotion(
            starts_on=self.today + dt.timedelta(days=1),
            ends_on=self.today + dt.timedelta(days=7),
        )

        self.assertIsNone(self.calculate())

    def test_inactive_promotion_is_ignored(self):
        self.create_promotion(is_active=False)

        self.assertIsNone(self.calculate())

    def test_largest_discount_wins_without_stacking(self):
        self.create_promotion(
            name="Small Discount",
            discount_type="percent",
            discount_value="10",
        )

        best = self.create_promotion(
            name="Best Discount",
            discount_type="percent",
            discount_value="25",
        )

        result = self.calculate()

        self.assertEqual(result["promotion"], best)
        self.assertEqual(result["discount"], D("25.00"))
        self.assertEqual(result["final_price"], D("75.00"))

    def test_fixed_discount_cannot_exceed_selling_price(self):
        self.create_promotion(
            discount_type="amount",
            discount_value="150",
        )

        result = self.calculate(price="100.00")

        self.assertEqual(result["discount"], D("100.00"))
        self.assertEqual(result["final_price"], D("0.00"))

    def test_percentage_discount_cannot_exceed_selling_price(self):
        self.create_promotion(
            discount_type="percent",
            discount_value="100",
        )

        result = self.calculate(price="100.00")

        self.assertEqual(result["discount"], D("100.00"))
        self.assertEqual(result["final_price"], D("0.00"))

    def test_no_promotion_returns_none(self):
        result = self.calculate()

        self.assertIsNone(result)

    def test_zero_or_negative_price_returns_none(self):
        self.create_promotion()

        self.assertIsNone(self.calculate(price="0"))
        self.assertIsNone(self.calculate(price="-10"))



class PromotionAccessTests(TestCase):

    def setUp(self):
        self.store, self.warehouse = make_store(code="ACCESS1")
        self.other_store, self.other_warehouse = make_store(code="ACCESS2")

        self.item = make_product(
            "Access Test Product",
            price="100.00",
            tax="exempt",
        )

        self.today = dt.date.today()
        self.User = get_user_model()

    def create_staff(self, username, store, permissions):
        user = self.User.objects.create_user(
            username=username,
            email=f"{username}@example.com",
            password="test-password",
            store=store,
        )

        perms = Permission.objects.filter(
            content_type__app_label="accounts",
            codename__in=permissions,
        )

        found = set(perms.values_list("codename", flat=True))
        self.assertEqual(found, set(permissions))

        user.user_permissions.add(*perms)
        return user

    def create_promotion(self, name, stores=None):
        promotion = Promotion.objects.create(
            name=name,
            discount_type=Promotion.DiscountType.PERCENT,
            discount_value=Decimal("10.00"),
            starts_on=self.today,
            ends_on=self.today + dt.timedelta(days=7),
            is_active=True,
        )

        promotion.products.add(self.item.product)

        if stores is not None:
            promotion.stores.set(stores)

        return promotion

    def test_store_employee_sees_global_and_own_store_promotions(self):
        global_promo = self.create_promotion("Global Promotion")
        own_promo = self.create_promotion(
            "Own Store Promotion",
            stores=[self.store],
        )
        other_promo = self.create_promotion(
            "Other Store Promotion",
            stores=[self.other_store],
        )

        user = self.create_staff(
            "access_cashier",
            self.store,
            ["view_products", "manage_products"],
        )

        self.client.force_login(user)

        response = self.client.get(reverse("promotions:list"))

        self.assertEqual(response.status_code, 200)

        content = response.content.decode()

        self.assertIn(global_promo.name, content)
        self.assertIn(own_promo.name, content)
        self.assertNotIn(other_promo.name, content)

    def test_store_employee_cannot_edit_global_promotion(self):
        promotion = self.create_promotion("Global Promotion")

        user = self.create_staff(
            "global_editor",
            self.store,
            ["view_products", "manage_products"],
        )

        self.client.force_login(user)

        response = self.client.get(
            reverse("promotions:edit", args=[promotion.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_store_employee_cannot_edit_shared_promotion(self):
        promotion = self.create_promotion(
            "Shared Promotion",
            stores=[self.store, self.other_store],
        )

        user = self.create_staff(
            "shared_editor",
            self.store,
            ["view_products", "manage_products"],
        )

        self.client.force_login(user)

        response = self.client.get(
            reverse("promotions:edit", args=[promotion.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_store_employee_can_edit_own_store_promotion(self):
        promotion = self.create_promotion(
            "Own Store Promotion",
            stores=[self.store],
        )

        user = self.create_staff(
            "own_editor",
            self.store,
            ["view_products", "manage_products"],
        )

        self.client.force_login(user)

        response = self.client.get(
            reverse("promotions:edit", args=[promotion.pk])
        )

        self.assertEqual(response.status_code, 200)

    def test_store_employee_cannot_delete_other_store_promotion(self):
        promotion = self.create_promotion(
            "Other Store Promotion",
            stores=[self.other_store],
        )

        user = self.create_staff(
            "delete_editor",
            self.store,
            ["view_products", "manage_products"],
        )

        self.client.force_login(user)

        response = self.client.post(
            reverse("promotions:delete", args=[promotion.pk])
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            Promotion.objects.filter(pk=promotion.pk).exists()
        )

    def test_owner_can_edit_global_and_shared_promotions(self):
        global_promo = self.create_promotion("Owner Global Promotion")
        shared_promo = self.create_promotion(
            "Owner Shared Promotion",
            stores=[self.store, self.other_store],
        )

        user = self.create_staff(
            "promotion_owner",
            self.store,
            [
                "view_products",
                "manage_products",
                "manage_settings",
            ],
        )

        self.client.force_login(user)

        global_response = self.client.get(
            reverse("promotions:edit", args=[global_promo.pk])
        )

        shared_response = self.client.get(
            reverse("promotions:edit", args=[shared_promo.pk])
        )

        self.assertEqual(global_response.status_code, 200)
        self.assertEqual(shared_response.status_code, 200)


    def test_store_employee_cannot_assign_promotion_to_another_store(self):
        promotion = self.create_promotion(
            "Own Store Promotion",
            stores=[self.store],
        )

        user = self.create_staff(
            "tamper_store_editor",
            self.store,
            ["view_products", "manage_products"],
        )

        self.client.force_login(user)

        response = self.client.post(
            reverse("promotions:edit", args=[promotion.pk]),
            {
                "name": "Modified Promotion",
                "description": "",
                "products": [self.item.product.pk],
                "stores": [self.other_store.pk],
                "discount_type": "percent",
                "discount_value": "20.00",
                "starts_on": self.today.isoformat(),
                "ends_on": (self.today + dt.timedelta(days=7)).isoformat(),
                "is_active": "on",
            },
        )

        self.assertEqual(response.status_code, 200)

        promotion.refresh_from_db()

        self.assertEqual(promotion.name, "Own Store Promotion")
        self.assertQuerySetEqual(
            promotion.stores.order_by("pk"),
            [self.store],
        )

    def test_store_employee_cannot_remove_all_store_assignments(self):
        promotion = self.create_promotion(
            "Own Store Promotion",
            stores=[self.store],
        )

        user = self.create_staff(
            "remove_store_editor",
            self.store,
            ["view_products", "manage_products"],
        )

        self.client.force_login(user)

        response = self.client.post(
            reverse("promotions:edit", args=[promotion.pk]),
            {
                "name": "Modified Promotion",
                "description": "",
                "products": [self.item.product.pk],
                "discount_type": "percent",
                "discount_value": "20.00",
                "starts_on": self.today.isoformat(),
                "ends_on": (self.today + dt.timedelta(days=7)).isoformat(),
                "is_active": "on",
            },
        )

        self.assertEqual(response.status_code, 200)

        promotion.refresh_from_db()

        self.assertEqual(promotion.name, "Own Store Promotion")
        self.assertQuerySetEqual(
            promotion.stores.order_by("pk"),
            [self.store],
        )
        
        
        

class PromotionConflictValidationTests(TestCase):

    def setUp(self):
        self.store, self.warehouse = make_store(code="CONFLICT1")
        self.other_store, self.other_warehouse = make_store(code="CONFLICT2")

        self.item = make_product(
            "Conflict Test Product",
            price="100.00",
            tax="exempt",
        )

        self.other_item = make_product(
            "Another Conflict Product",
            price="150.00",
            tax="exempt",
        )

        self.today = dt.date.today()

    def create_promotion(
        self,
        name,
        products=None,
        stores=None,
        starts_on=None,
        ends_on=None,
        is_active=True,
    ):
        promotion = Promotion.objects.create(
            name=name,
            discount_type=Promotion.DiscountType.PERCENT,
            discount_value=Decimal("10.00"),
            starts_on=starts_on or self.today,
            ends_on=ends_on or self.today + dt.timedelta(days=7),
            is_active=is_active,
        )

        promotion.products.set(products or [self.item.product])

        if stores is not None:
            promotion.stores.set(stores)

        return promotion

    def form_data(
        self,
        name="New Promotion",
        products=None,
        stores=None,
        starts_on=None,
        ends_on=None,
    ):
        return {
            "name": name,
            "description": "",
            "products": [
                product.pk
                for product in (products or [self.item.product])
            ],
            "stores": [store.pk for store in (stores or [])],
            "discount_type": "percent",
            "discount_value": "15.00",
            "starts_on": (starts_on or self.today).isoformat(),
            "ends_on": (
                ends_on or self.today + dt.timedelta(days=7)
            ).isoformat(),
            "is_active": "on",
        }

    def test_same_product_same_store_overlapping_dates_is_rejected(self):
        self.create_promotion(
            "Existing Promotion",
            stores=[self.store],
        )

        form = PromotionForm(
            data=self.form_data(
                stores=[self.store],
                starts_on=self.today + dt.timedelta(days=3),
                ends_on=self.today + dt.timedelta(days=10),
            ),
        )

        self.assertFalse(form.is_valid())
        self.assertIn("products", form.errors)

    def test_same_product_same_store_consecutive_dates_is_allowed(self):
        self.create_promotion(
            "Existing Promotion",
            stores=[self.store],
            ends_on=self.today + dt.timedelta(days=7),
        )

        form = PromotionForm(
            data=self.form_data(
                stores=[self.store],
                starts_on=self.today + dt.timedelta(days=8),
                ends_on=self.today + dt.timedelta(days=15),
            ),
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_same_product_different_stores_is_allowed(self):
        self.create_promotion(
            "Existing Promotion",
            stores=[self.store],
        )

        form = PromotionForm(
            data=self.form_data(stores=[self.other_store]),
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_global_and_store_specific_overlap_is_rejected(self):
        self.create_promotion(
            "Global Promotion",
            stores=None,
        )

        form = PromotionForm(
            data=self.form_data(stores=[self.store]),
        )

        self.assertFalse(form.is_valid())
        self.assertIn("products", form.errors)

    def test_different_products_with_overlapping_dates_are_allowed(self):
        self.create_promotion(
            "Existing Promotion",
            stores=[self.store],
        )

        form = PromotionForm(
            data=self.form_data(
                products=[self.other_item.product],
                stores=[self.store],
            ),
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_inactive_existing_promotion_does_not_block_new_promotion(self):
        self.create_promotion(
            "Inactive Promotion",
            stores=[self.store],
            is_active=False,
        )

        form = PromotionForm(
            data=self.form_data(stores=[self.store]),
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_editing_promotion_does_not_conflict_with_itself(self):
        promotion = self.create_promotion(
            "Existing Promotion",
            stores=[self.store],
        )

        form = PromotionForm(
            data=self.form_data(
                name="Updated Promotion",
                stores=[self.store],
            ),
            instance=promotion,
        )

        self.assertTrue(form.is_valid(), form.errors)


class PromotionExpiryStatusTests(TestCase):

    def setUp(self):
        self.today = dt.date.today()

    def create_promotion(self, ends_on, starts_on=None, is_active=True):
        return Promotion.objects.create(
            name="Expiry Test Promotion",
            discount_type=Promotion.DiscountType.PERCENT,
            discount_value=Decimal("10.00"),
            starts_on=starts_on or self.today,
            ends_on=ends_on,
            is_active=is_active,
        )

    def test_promotion_ending_today_is_expiring_soon(self):
        promotion = self.create_promotion(
            ends_on=self.today,
        )

        self.assertEqual(promotion.display_status, "expiring_soon")

    def test_promotion_ending_within_seven_days_is_expiring_soon(self):
        promotion = self.create_promotion(
            ends_on=self.today + dt.timedelta(days=7),
        )

        self.assertEqual(promotion.display_status, "expiring_soon")

    def test_promotion_ending_after_seven_days_is_active(self):
        promotion = self.create_promotion(
            ends_on=self.today + dt.timedelta(days=8),
        )

        self.assertEqual(promotion.display_status, "active")

    def test_promotion_that_ended_yesterday_is_expired(self):
        promotion = self.create_promotion(
            ends_on=self.today - dt.timedelta(days=1),
            starts_on=self.today - dt.timedelta(days=10),
        )

        self.assertEqual(promotion.display_status, "expired")

    def test_future_promotion_is_scheduled(self):
        promotion = self.create_promotion(
            starts_on=self.today + dt.timedelta(days=2),
            ends_on=self.today + dt.timedelta(days=5),
        )

        self.assertEqual(promotion.display_status, "scheduled")

    def test_inactive_promotion_remains_inactive(self):
        promotion = self.create_promotion(
            ends_on=self.today + dt.timedelta(days=2),
            is_active=False,
        )

        self.assertEqual(promotion.display_status, "inactive")
