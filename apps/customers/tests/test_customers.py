from decimal import Decimal

from django.urls import reverse

from apps.core.factories import make_product, make_store, stock_in
from apps.core.testing import RoleTestCase
from apps.customers.models import Customer
from apps.sales import services


class CustomerTests(RoleTestCase):
    def test_cashier_can_register_and_edit_customers(self):
        self.client.force_login(self.cashier)
        resp = self.client.post(reverse("customers:customer_create"), {"name": "Maria Santos", "phone": "0917", "email": "", "address": "",
                                                                      "discount_percent": "5", "notes": "", "is_active": "on"})
        customer = Customer.objects.get()
        self.assertRedirects(resp, reverse("customers:customer_detail", args=[customer.pk]))
        self.client.post(reverse("customers:customer_edit", args=[customer.pk]), {"name": "Maria S.", "phone": "0917", "discount_percent": "7", "is_active": "on"})
        customer.refresh_from_db()
        self.assertEqual((customer.name, customer.discount_percent), ("Maria S.", Decimal("7.00")))

    def test_discount_must_be_a_valid_percentage(self):
        self.client.force_login(self.cashier)
        resp = self.client.post(reverse("customers:customer_create"), {"name": "X", "discount_percent": "150", "is_active": "on"})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Customer.objects.exists())

    def test_roles_without_customer_access_are_refused(self):
        for user in (self.inventory, self.accountant, self.purchasing):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("customers:customer_list")).status_code, 403, user.username)

    def test_search_and_deactivate(self):
        Customer.objects.create(name="Juan Dela Cruz", phone="0999")
        ana = Customer.objects.create(name="Ana Reyes", phone="0888")
        self.client.force_login(self.manager)
        resp = self.client.get(reverse("customers:customer_list"), {"q": "0999"})
        self.assertEqual([c.name for c in resp.context["page_obj"]], ["Juan Dela Cruz"])
        self.client.post(reverse("customers:customer_toggle", args=[ana.pk]))
        ana.refresh_from_db()
        self.assertFalse(ana.is_active)
        found = self.client.get(reverse("customers:api_search"), {"q": "Ana"}).json()["results"]
        self.assertEqual(found, [])  # inactive customers are not offered at the POS

    def test_pos_search_returns_discount_and_points(self):
        Customer.objects.create(name="Pedro Garcia", discount_percent=10, loyalty_points=4)
        self.client.force_login(self.cashier)
        row = self.client.get(reverse("customers:api_search"), {"q": "Pedro"}).json()["results"][0]
        self.assertEqual((row["discount"], row["points"]), ("10.00", 4))
        self.assertEqual(self.client.get(reverse("customers:api_search"), {"q": "P"}).json()["results"], [])

    def test_purchase_history_on_the_detail_page(self):
        store, wh = make_store()
        item = make_product("Soap", price="50.00", tax="exempt")
        stock_in(item, wh, 10)
        customer = Customer.objects.create(name="Liza Mendoza")
        import uuid

        sale, _ = services.checkout(user=self.cashier, store=store, warehouse=wh, lines=[{"variant": item, "quantity": Decimal("2")}],
                                    payments=[{"method": "cash", "amount": "100"}], idempotency_key=uuid.uuid4(), customer=customer)
        self.client.force_login(self.manager)
        page = self.client.get(reverse("customers:customer_detail", args=[customer.pk]))
        self.assertContains(page, sale.number)
        self.assertEqual((page.context["sale_count"], page.context["spent"]), (1, Decimal("100.00")))
