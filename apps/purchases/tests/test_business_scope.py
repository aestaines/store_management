import datetime as dt
from decimal import Decimal

from django.urls import reverse

from apps.catalog.models import Product
from apps.core.factories import make_product, make_store
from apps.core.testing import RoleTestCase
from apps.purchases import services
from apps.purchases.models import GoodsReceipt, PurchaseOrder, PurchasePayment, PurchaseReturn
from apps.stores.models import BusinessEntity
from apps.suppliers.models import Supplier, SupplierProduct


class PurchasingScopeTests(RoleTestCase):
    def setUp(self):
        self.a = BusinessEntity.objects.create(code="A", registered_name="Alpha")
        self.b = BusinessEntity.objects.create(code="B", registered_name="Beta")
        self.store, self.wh = make_store(business_entity=self.a)
        _, self.remote = make_store(code="OTHER", is_default=False, business_entity=self.b)
        self.manager.store = self.store
        self.manager.save(update_fields=["store"])
        self.client.force_login(self.manager)
        self.local = Supplier.objects.create(name="Local supplier", business_entity=self.a)
        self.foreign = Supplier.objects.create(name="Other supplier", business_entity=self.b)
        self.item = make_product("Local item")
        self.other = make_product("Outside item")
        for variant, business in ((self.item, self.a), (self.other, self.b)):
            variant.product.business_entity = business
            variant.product.save(update_fields=["business_entity"])

    def draft(self, **overrides):
        data = dict(user=self.manager, supplier=self.local, warehouse=self.wh,
                    order_date=dt.date.today(), expected_date=None, discount_amount=0,
                    tax_rate=0, notes="", lines=[{"variant": self.item, "quantity": 2, "unit_cost": 10}])
        data.update(overrides)
        return services.save_order(**data)

    def approved(self):
        po = self.draft()
        services.submit(po, self.manager)
        return services.approve(po, self.manager)

    def test_supplier_registration_and_management(self):
        data = {"name": "New vendor", "payment_terms": "cod", "is_active": "on", "business_entity": self.b.pk}
        self.assertEqual(self.client.post(reverse("suppliers:supplier_create"), data).status_code, 302)
        self.assertEqual(Supplier.objects.get(name="New vendor").business_entity, self.a)
        Supplier.objects.create(name="Unassigned vendor")
        page = self.client.get(reverse("suppliers:supplier_list"))
        self.assertContains(page, self.local.name)
        self.assertNotContains(page, self.foreign.name)
        self.assertNotContains(page, "Unassigned vendor")
        for action in ("supplier_detail", "supplier_edit", "supplier_toggle"):
            url = reverse("suppliers:" + action, args=[self.foreign.pk])
            self.assertEqual(self.client.post(url, data).status_code, 404)
        self.foreign.refresh_from_db()
        self.assertTrue(self.foreign.is_active)

    def test_catalogue_picker_does_not_echo_foreign_product(self):
        url = reverse("suppliers:supplier_product_add", args=[self.local.pk])
        response = self.client.post(url, {"variant": self.other.pk, "last_cost": "10"})
        self.assertNotContains(response, self.other.product.name)
        self.assertFalse(SupplierProduct.objects.exists())
        entry = SupplierProduct.objects.create(supplier=self.foreign, variant=self.other)
        delete = reverse("suppliers:supplier_product_delete", args=[entry.pk])
        self.assertEqual(self.client.post(delete).status_code, 404)
        self.assertTrue(SupplierProduct.objects.filter(pk=entry.pk).exists())

    def test_order_and_return_forms_filter_choices_and_posted_lines(self):
        for action in ("order_create", "return_create"):
            url = reverse("purchases:" + action)
            fields = self.client.get(url).context["form"].fields
            self.assertEqual(list(fields["supplier"].queryset), [self.local])
            self.assertEqual(list(fields["warehouse"].queryset), [self.wh])
            response = self.client.post(url, {
                "supplier": self.local.pk, "warehouse": self.wh.pk, "order_date": dt.date.today().isoformat(),
                "variant": [self.other.pk], "quantity": ["1"], "unit_cost": ["10"], "reason": "Return",
            })
            self.assertNotContains(response, self.other.product.name)
        self.assertFalse(PurchaseOrder.objects.exists())
        self.assertFalse(PurchaseReturn.objects.exists())

    def test_service_checks_every_input_before_writing(self):
        for change in ({"supplier": self.foreign}, {"warehouse": self.remote},
                       {"lines": [{"variant": self.other, "quantity": 1, "unit_cost": 5}]}):
            with self.assertRaises(services.PurchaseError):
                self.draft(**change)
        self.assertFalse(PurchaseOrder.objects.exists())
        with self.assertRaises(services.PurchaseError):
            services.create_return(user=self.manager, supplier=self.foreign, warehouse=self.wh,
                                   lines=[{"variant": self.item, "quantity": 1, "unit_cost": 5}], reason="Wrong")
        self.assertFalse(PurchaseReturn.objects.exists())

    def test_receiving_rechecks_ownership_after_approval(self):
        po = self.approved()
        Product.objects.filter(pk=self.item.product_id).update(business_entity=self.b)
        with self.assertRaises(services.PurchaseError):
            services.receive(po, self.manager, [{"item": po.items.get(), "quantity": 1}])
        self.assertFalse(GoodsReceipt.objects.exists())
        self.assertEqual(self.client.get(reverse("purchases:order_detail", args=[po.pk])).status_code, 404)

    def test_foreign_order_receipt_and_payment_are_unavailable(self):
        po = PurchaseOrder.objects.create(supplier=self.foreign, warehouse=self.remote)
        receipt = GoodsReceipt.objects.create(purchase_order=po, warehouse=self.remote)
        for url in (reverse("purchases:order_detail", args=[po.pk]),
                    reverse("purchases:receipt_detail", args=[receipt.pk]),
                    reverse("purchases:payment_create") + f"?supplier={self.foreign.pk}",
                    reverse("purchases:payment_create") + f"?po={po.pk}"):
            self.assertEqual(self.client.get(url).status_code, 404)
        with self.assertRaises(services.PurchaseError):
            services.record_payment(user=self.manager, supplier=self.foreign, amount=1, method="cash")
        self.assertFalse(PurchasePayment.objects.exists())

    def test_local_receiving_and_payment_exclude_mismatched_history(self):
        po = self.approved()
        services.receive(po, self.manager, [{"item": po.items.get(), "quantity": Decimal("2")}])
        services.record_payment(user=self.manager, supplier=self.local, purchase_order=po, amount=5, method="cash")
        GoodsReceipt.objects.create(purchase_order=po, warehouse=self.remote, total=500)
        detail = self.client.get(reverse("suppliers:supplier_detail", args=[self.local.pk]))
        self.assertEqual(detail.context["balance"], Decimal("15"))
        self.assertEqual(po.balance_due, Decimal("15"))

    def test_unlinked_payment_counts_once_across_branches_without_exposing_orders(self):
        _, sibling = make_store(code="SIB", is_default=False, business_entity=self.a)
        order = PurchaseOrder.objects.create(supplier=self.local, warehouse=sibling)
        GoodsReceipt.objects.create(purchase_order=order, warehouse=sibling, total=40)
        po = self.approved()
        services.receive(po, self.manager, [{"item": po.items.get(), "quantity": Decimal("2")}])
        services.record_payment(user=self.manager, supplier=self.local, amount=55, method="cash")
        page = self.client.get(reverse("suppliers:supplier_detail", args=[self.local.pk]))
        self.assertEqual(page.context["balance"], Decimal("5"))
        self.assertEqual(list(page.context["orders"]), [po])
        with self.assertRaises(services.PurchaseError):
            services.record_payment(user=self.manager, supplier=self.local, purchase_order=po,
                                    amount=10, method="cash")
