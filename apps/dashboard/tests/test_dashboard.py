from decimal import Decimal

from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.core.factories import make_product, make_store, stock_in
from apps.core.testing import RoleTestCase
from apps.stores.models import Warehouse

User = get_user_model()


class DashboardTests(RoleTestCase):
    def test_system_counts_come_from_the_database(self):
        make_store()
        User.objects.filter(pk=self.cashier.pk).update(is_active=False)
        self.client.force_login(self.owner)
        system = self.client.get(reverse("dashboard:index")).context["system"]
        self.assertEqual(system["active_users"], User.objects.filter(is_active=True).count())
        self.assertEqual(system["stores"], 1)
        self.assertEqual(system["warehouses"], 1)

    def test_inventory_cards_use_real_stock(self):
        store, wh = make_store()
        in_stock, low, out = make_product(reorder=5), make_product(reorder=10), make_product()
        stock_in(in_stock, wh, 50)
        stock_in(low, wh, 4)
        self.client.force_login(self.owner)
        ctx = self.client.get(reverse("dashboard:index")).context
        self.assertEqual(ctx["stock_status"], {"out": 1, "low": 1})
        self.assertEqual(ctx["total_products"], 3)
        self.assertEqual(ctx["valuation"], Decimal("3240.00"))

    def test_each_role_only_gets_the_figures_it_may_see(self):
        make_store()
        self.client.force_login(self.cashier)
        ctx = self.client.get(reverse("dashboard:index")).context
        self.assertTrue(ctx["can_sales"])
        self.assertFalse(ctx["can_inventory"])
        self.assertNotIn("valuation", ctx)
        self.assertNotIn("system", ctx)
        self.client.force_login(self.inventory)
        ctx = self.client.get(reverse("dashboard:index")).context
        self.assertFalse(ctx["can_sales"])
        self.assertNotIn("valuation", ctx)  # inventory staff cannot see cost values

    def test_landing_page_and_redirect_for_signed_in_users(self):
        self.assertContains(self.client.get(reverse("home")), "Log in")
        self.client.force_login(self.owner)
        self.assertRedirects(self.client.get(reverse("home")), reverse("dashboard:index"), fetch_redirect_response=False)
