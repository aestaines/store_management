import uuid
from decimal import Decimal
from unittest.mock import patch

from django.urls import reverse

from apps.core.factories import make_product, make_store, stock_in
from apps.core.testing import RoleTestCase
from apps.customers.models import Customer
from apps.sales import services
from apps.stores.models import BusinessEntity


class CustomerTests(RoleTestCase):
    def test_cashier_can_register_and_edit_customers(self):
        make_store()
        self.client.force_login(self.cashier)
        resp = self.client.post(reverse("customers:customer_create"), {"name": "Maria Santos", "phone": "0917", "email": "", "address": "",
                                                                      "discount_percent": "5", "notes": "", "is_active": "on"})
        customer = Customer.objects.get()
        self.assertRedirects(resp, reverse("customers:customer_detail", args=[customer.pk]))
        self.client.post(reverse("customers:customer_edit", args=[customer.pk]), {"name": "Maria S.", "phone": "0917", "discount_percent": "7", "is_active": "on"})
        customer.refresh_from_db()
        self.assertEqual((customer.name, customer.discount_percent), ("Maria S.", Decimal("7.00")))

    def test_discount_must_be_a_valid_percentage(self):
        make_store()
        self.client.force_login(self.cashier)
        resp = self.client.post(reverse("customers:customer_create"), {"name": "X", "discount_percent": "150", "is_active": "on"})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Customer.objects.exists())

    def test_roles_without_customer_access_are_refused(self):
        for user in (self.inventory, self.accountant, self.purchasing):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("customers:customer_list")).status_code, 403, user.username)

    def test_search_and_deactivate(self):
        make_store()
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
        make_store()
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

        sale, _ = services.checkout(user=self.cashier, store=store, warehouse=wh, lines=[{"variant": item, "quantity": Decimal("2")}],
                                    payments=[{"method": "cash", "amount": "100"}], idempotency_key=uuid.uuid4(), customer=customer)
        self.client.force_login(self.manager)
        page = self.client.get(reverse("customers:customer_detail", args=[customer.pk]))
        self.assertContains(page, sale.number)
        self.assertEqual((page.context["sale_count"], page.context["spent"]), (1, Decimal("100.00")))

    def test_pos_search_without_store_returns_nothing(self):
        Customer.objects.create(name="Pedro")
        self.client.force_login(self.cashier)
        response = self.client.get(reverse("customers:api_search"), {"q": "Pedro"})
        self.assertEqual(response.json(), {"results": []})

    def test_pos_search_only_returns_active_customers_of_store_business(self):
        business = BusinessEntity.objects.create(code="A", registered_name="Alpha")
        other = BusinessEntity.objects.create(code="B", registered_name="Beta")
        make_store(business_entity=business)
        local = Customer.objects.create(name="Pedro A", business_entity=business)
        Customer.objects.create(name="Pedro B", business_entity=other)
        Customer.objects.create(name="Pedro C")
        Customer.objects.create(name="Pedro D", business_entity=business, is_active=False)
        self.client.force_login(self.cashier)
        results = self.client.get(reverse("customers:api_search"), {"q": "Pedro"}).json()["results"]
        self.assertEqual([row["id"] for row in results], [local.pk])

    def test_pos_rejects_unavailable_customer_before_processing_cart(self):
        business = BusinessEntity.objects.create(code="A", registered_name="Alpha")
        other = BusinessEntity.objects.create(code="B", registered_name="Beta")
        make_store(business_entity=business)
        foreign = Customer.objects.create(name="Foreign", business_entity=other)
        inactive = Customer.objects.create(name="Inactive", business_entity=business, is_active=False)
        legacy = Customer.objects.create(name="Legacy")
        self.client.force_login(self.cashier)
        with patch("apps.sales.views.get_owned_terminal", return_value=(None, None)), \
                patch("apps.sales.views.require_owned_terminal", return_value=None):
            for action in ("api_preview", "api_checkout", "api_hold"):
                for pk in (foreign.pk, inactive.pk, legacy.pk, "invalid", True, 0):
                    with self.subTest(action=action, pk=pk):
                        response = self.client.post(
                            reverse(f"sales:{action}"), {"customer_id": pk, "key": str(uuid.uuid4())},
                            content_type="application/json",
                        )
                        self.assertEqual(response.status_code, 400)
                        self.assertEqual(response.json()["error"], "The selected customer was not found.")

    def test_hold_and_checkout_recheck_customer_business(self):
        business = BusinessEntity.objects.create(code="A", registered_name="Alpha")
        store, warehouse = make_store(business_entity=business)
        customer = Customer.objects.create(name="Changed", business_entity=business)
        Customer.objects.filter(pk=customer.pk).update(business_entity=None)
        with self.assertRaisesMessage(services.SaleError, "The selected customer was not found."):
            services.hold_sale(user=self.cashier, store=store, warehouse=warehouse,
                               lines=[{"variant": make_product(), "quantity": 1}], customer=customer)
        with self.assertRaisesMessage(services.SaleError, "The selected customer was not found."):
            services.checkout(user=self.cashier, store=store, warehouse=warehouse, lines=[],
                              payments=[], idempotency_key=uuid.uuid4(), customer=customer)

    def test_customer_management_uses_store_business_and_ignores_posted_business(self):
        business = BusinessEntity.objects.create(code="A", registered_name="Alpha")
        other = BusinessEntity.objects.create(code="B", registered_name="Beta")
        make_store(business_entity=business)
        foreign = Customer.objects.create(name="Foreign", business_entity=other)
        Customer.objects.create(name="Legacy")
        self.client.force_login(self.cashier)
        data = {"name": "Local", "discount_percent": "0", "is_active": "on", "business_entity": other.pk}
        response = self.client.post(reverse("customers:customer_create"), data)
        local = Customer.objects.get(name="Local")
        self.assertEqual(local.business_entity_id, business.pk)
        self.assertRedirects(response, reverse("customers:customer_detail", args=[local.pk]))
        page = self.client.get(reverse("customers:customer_list"))
        self.assertEqual(list(page.context["page_obj"]), [local])
        results = self.client.get(reverse("customers:api_search"), {"q": "Local"}).json()["results"]
        self.assertEqual([row["id"] for row in results], [local.pk])
        detail = reverse("customers:customer_detail", args=[foreign.pk])
        self.assertEqual(self.client.get(detail).status_code, 404)
        for action in ("customer_edit", "customer_toggle"):
            url = reverse(f"customers:{action}", args=[foreign.pk])
            self.assertEqual(self.client.post(url, data).status_code, 404)
        foreign.refresh_from_db()
        self.assertEqual((foreign.name, foreign.is_active), ("Foreign", True))

    def test_customer_management_requires_store(self):
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse("customers:customer_list")).status_code, 403)
        response = self.client.post(reverse("customers:customer_create"), {
            "name": "No branch", "discount_percent": "0", "is_active": "on",
        })
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Customer.objects.exists())
