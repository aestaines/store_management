import uuid

from django.urls import reverse

from apps.core.factories import make_product, make_store, stock_in
from apps.core.testing import RoleTestCase
from apps.sales import services
from apps.sales.models import Sale
from apps.stores.models import BusinessEntity, TaxRegistrationStatus


class ReceiptSellerIdentityTests(RoleTestCase):
    def setUp(self):
        self.store, self.warehouse = make_store()
        self.product = make_product("Receipt test item", price="112.00")
        stock_in(self.product, self.warehouse, 5)
        self.sale, _ = services.checkout(
            user=self.cashier,
            store=self.store,
            warehouse=self.warehouse,
            lines=[{"variant": self.product, "quantity": 1}],
            payments=[{"method": "cash", "amount": "112.00"}],
            idempotency_key=uuid.uuid4(),
        )
        self.client.force_login(self.cashier)

    def test_receipt_uses_registered_entity_and_branch_identity(self):
        entity = BusinessEntity.objects.create(
            code="TAXPAYER-01",
            registered_name="Example Registered Corporation",
            business_name="Example Retail",
            tin="123-456-789",
            tax_registration_status=TaxRegistrationStatus.VAT,
            registered_address="Head Office Address",
        )
        self.store.business_entity = entity
        self.store.branch_code = "00002"
        self.store.address = "Registered Branch Address"
        self.store.city = "Pasig City"
        self.store.province = "Metro Manila"
        self.store.postal_code = "1600"
        self.store.tin = "999-999-999"
        self.store.save()

        response = self.client.get(reverse("sales:receipt", args=[self.sale.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_quantity"], 1)
        self.assertContains(response, "Total quantity")
        self.assertContains(response, "Example Registered Corporation")
        self.assertContains(response, "Example Retail")
        self.assertContains(response, "VAT REGISTERED")
        self.assertContains(response, "123-456-789")
        self.assertContains(response, "-00002")
        self.assertContains(response, "Registered Branch Address")
        self.assertNotContains(response, "999-999-999")

    def test_receipt_shows_vat_breakdown_and_uses_checkout_tax_snapshots(self):
        exempt_product = make_product("Exempt item", price="50.00", tax="exempt")
        zero_product = make_product("Zero-rated item", price="25.00", tax="zero")
        stock_in(exempt_product, self.warehouse, 5)
        stock_in(zero_product, self.warehouse, 5)

        sale, _ = services.checkout(
            user=self.cashier,
            store=self.store,
            warehouse=self.warehouse,
            lines=[
                {"variant": self.product, "quantity": 1},
                {"variant": exempt_product, "quantity": 1},
                {"variant": zero_product, "quantity": 1},
            ],
            payments=[{"method": "cash", "amount": "187.00"}],
            idempotency_key=uuid.uuid4(),
        )

        # Changing store pricing settings later must not rewrite this completed sale.
        self.store.prices_include_tax = False
        self.store.save(update_fields=["prices_include_tax"])

        # Changing product setup later must not rewrite the tax classification
        # that was applied to this completed transaction.
        self.product.product.tax_type = "exempt"
        self.product.product.save(update_fields=["tax_type"])

        response = self.client.get(reverse("sales:receipt", args=[sale.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "VATable Sales (net of VAT)")
        self.assertContains(response, "100.00")
        self.assertContains(response, "VAT (12.00%)")
        self.assertContains(response, "12.00")
        self.assertContains(response, "Zero-Rated Sales")
        self.assertContains(response, "25.00")
        self.assertContains(response, "VAT-Exempt Sales")
        self.assertContains(response, "50.00")
        self.assertContains(response, "Total Sales (including applicable VAT)")
        self.assertContains(response, "Prices: VAT-inclusive")
        self.assertContains(response, "187.00")
        self.assertNotContains(response, "Subtotal")

    def test_receipt_displays_vat_exclusive_line_total_and_pricing_mode(self):
        self.store.prices_include_tax = False
        self.store.save(update_fields=["prices_include_tax"])

        sale, _ = services.checkout(
            user=self.cashier,
            store=self.store,
            warehouse=self.warehouse,
            lines=[{"variant": self.product, "quantity": 1}],
            payments=[{"method": "cash", "amount": "125.44"}],
            idempotency_key=uuid.uuid4(),
        )
        self.assertFalse(sale.prices_include_tax)

        # A later settings change must not rewrite the completed sale receipt.
        self.store.prices_include_tax = True
        self.store.save(update_fields=["prices_include_tax"])

        response = self.client.get(reverse("sales:receipt", args=[sale.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Prices: VAT-exclusive")
        self.assertContains(response, "VATable Sales (net of VAT)")
        self.assertContains(response, "112.00")
        self.assertContains(response, "VAT (12.00%)")
        self.assertContains(response, "13.44")
        self.assertContains(response, "Line total")
        self.assertContains(response, "125.44")
        self.assertContains(response, "Total Sales (including applicable VAT)")
    def test_receipt_shows_customer_policy_only_when_enabled(self):
        self.store.receipt_policy_text = "Please present your receipt for exchanges."
        self.store.receipt_policy_enabled = False
        self.store.save(update_fields=["receipt_policy_text", "receipt_policy_enabled"])

        response = self.client.get(reverse("sales:receipt", args=[self.sale.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Please present your receipt for exchanges.")

        self.store.receipt_policy_enabled = True
        self.store.save(update_fields=["receipt_policy_enabled"])
        response = self.client.get(reverse("sales:receipt", args=[self.sale.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please present your receipt for exchanges.")

    def test_receipt_uses_legacy_store_identity_when_entity_is_unassigned(self):
        self.store.tin = "987-654-321"
        self.store.address = "Legacy Store Address"
        self.store.save()

        response = self.client.get(reverse("sales:receipt", args=[self.sale.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.store.name)
        self.assertContains(response, "987-654-321")
        self.assertContains(response, "Legacy Store Address")

    def test_checkout_rejects_invalid_product_tax_classification(self):
        self.product.product.tax_type = "non_vat"
        self.product.product.save(update_fields=["tax_type"])
        self.product.refresh_from_db()

        with self.assertRaisesRegex(
            services.SaleError,
            "invalid tax classification",
        ):
            services.prepare_lines(
                self.store,
                [{"variant": self.product, "quantity": 1}],
                Sale.PriceType.RETAIL,
                "",
                0,
            )

    def test_receipt_flags_legacy_unclassified_sale_items(self):
        item = self.sale.items.get()
        item.tax_type = "non_vat"
        item.save(update_fields=["tax_type"])

        response = self.client.get(reverse("sales:receipt", args=[self.sale.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["tax_summary"]["unclassified_sales"], item.net_amount)
        self.assertEqual(response.context["tax_summary"]["unclassified_items"], [item.product_name])
        self.assertEqual(response.context["tax_summary"]["reconciliation_difference"], 0)
        self.assertContains(response, "Unclassified Sales (review)")
        self.assertContains(response, "Tax summary requires review.")
        self.assertContains(response, item.product_name)
