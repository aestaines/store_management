import datetime as dt
from decimal import Decimal

from django.urls import reverse

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import BusinessEntityMembership
from apps.accounts.store_access import assign_user_to_store
from apps.audit_logs.models import AuditLog
from apps.catalog.models import UnitConversion
from apps.core.factories import make_product, make_store, make_unit, on_hand, stock_in
from apps.core.testing import RoleTestCase
from apps.inventory.models import StockMovement
from apps.inventory.services import InsufficientStock
from apps.purchases import services
from apps.purchases.models import PurchaseOrder
from apps.purchases.selectors import annotate_supplier_balance, supplier_balance
from apps.purchases.services import PurchaseError
from apps.suppliers.models import Supplier

TODAY = dt.date.today()


class PurchaseBase(RoleTestCase):
    def setUp(self):
        self.store, self.wh = make_store()
        self.supplier = Supplier.objects.create(name="Metro Trading")
        self.case = make_unit("case")
        self.item = make_product("Soda", base="pcs", purchase_unit=self.case, cost="60")
        UnitConversion.objects.create(from_unit=self.case, to_unit=self.item.product.base_unit, factor=24, product=self.item.product)

    def draft(self, qty="2", cost="1200", discount="100", tax="12", variant=None):
        return services.save_order(
            user=self.purchasing, supplier=self.supplier, warehouse=self.wh, order_date=TODAY, expected_date=None,
            discount_amount=Decimal(discount), tax_rate=Decimal(tax), notes="",
            lines=[{"variant": variant or self.item, "quantity": Decimal(qty), "unit_cost": Decimal(cost)}])

    def approved(self, **kw):
        po = self.draft(**kw)
        services.submit(po, self.purchasing)
        return services.approve(po, self.manager)


class WorkflowTests(PurchaseBase):
    def test_draft_totals_and_no_stock_change(self):
        po = self.draft()
        self.assertEqual((po.subtotal, po.discount_amount, po.tax_amount, po.total),
                         (Decimal("2400.00"), Decimal("100.00"), Decimal("276.00"), Decimal("2576.00")))
        self.assertEqual(po.status, "draft")
        self.assertTrue(po.number.startswith("PO-"))
        self.assertEqual(on_hand(self.item), 0)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_goods_cannot_be_received_before_approval(self):
        po = self.draft()
        line = [{"item": po.items.get(), "quantity": Decimal("1")}]
        with self.assertRaises(PurchaseError):
            services.receive(po, self.manager, line)
        services.submit(po, self.purchasing)
        with self.assertRaises(PurchaseError):
            services.receive(po, self.manager, line)

    def test_partial_then_full_receiving_converts_units_and_updates_cost(self):
        po = self.approved()
        item = po.items.get()
        r1 = services.receive(po, self.inventory, [{"item": item, "quantity": Decimal("1")}])
        po.refresh_from_db()
        self.assertEqual(po.status, "partial")
        self.assertEqual(on_hand(self.item, self.wh), Decimal("24"))
        self.assertEqual(r1.total, Decimal("1288.00"))  # 1200 x (2576 / 2400)
        self.item.refresh_from_db()
        self.assertEqual(self.item.cost_price, Decimal("50.0000"))  # 1200 per case = 50 per piece
        with self.assertRaises(PurchaseError):
            services.receive(po, self.inventory, [{"item": item, "quantity": Decimal("2")}])
        services.receive(po, self.inventory, [{"item": item, "quantity": Decimal("1")}])
        po.refresh_from_db()
        self.assertEqual(po.status, "received")
        self.assertEqual(on_hand(self.item, self.wh), Decimal("48"))
        self.assertEqual(po.received_total, Decimal("2576.00"))
        self.assertEqual(StockMovement.objects.filter(movement_type="purchase_receipt").count(), 2)

    def test_receiving_nothing_is_an_error_and_rolls_back(self):
        po = self.approved()
        with self.assertRaises(PurchaseError):
            services.receive(po, self.inventory, [{"item": po.items.get(), "quantity": Decimal("0")}])
        self.assertEqual(po.receipts.count(), 0)

    def test_batch_and_expiry_are_required_for_tracked_products(self):
        milk = make_product("Milk", expiry=True)
        po = self.draft(variant=milk, qty="10", cost="50", discount="0", tax="0")
        services.submit(po, self.purchasing)
        services.approve(po, self.manager)
        item = po.items.get()
        with self.assertRaises(PurchaseError):
            services.receive(po, self.inventory, [{"item": item, "quantity": Decimal("10")}])
        services.receive(po, self.inventory, [{"item": item, "quantity": Decimal("10"), "batch_number": "M1", "expiry_date": TODAY + dt.timedelta(days=14)}])
        from apps.inventory.models import StockLevel

        self.assertEqual(StockLevel.objects.get(variant=milk).batch.batch_number, "M1")

    def test_status_rules_for_editing_and_cancelling(self):
        po = self.draft()
        with self.assertRaises(PurchaseError):
            services.submit(PurchaseOrder.objects.create(supplier=self.supplier, warehouse=self.wh), self.purchasing)  # no lines
        services.submit(po, self.purchasing)
        with self.assertRaises(PurchaseError):
            services.save_order(po=po, user=self.purchasing, supplier=self.supplier, warehouse=self.wh, order_date=TODAY, expected_date=None,
                                discount_amount=0, tax_rate=0, notes="", lines=[{"variant": self.item, "quantity": 1, "unit_cost": 1}])
        services.return_to_draft(po, self.purchasing)
        self.assertEqual(services.cancel(po, self.purchasing).status, "cancelled")
        po2 = self.approved()
        services.receive(po2, self.inventory, [{"item": po2.items.get(), "quantity": Decimal("1")}])
        with self.assertRaises(PurchaseError):
            services.cancel(po2, self.purchasing)

    def test_line_validation(self):
        with self.assertRaises(PurchaseError):
            self.draft(qty="1.5")  # a case cannot be split
        with self.assertRaises(PurchaseError):
            self.draft(discount="9999")
        with self.assertRaises(PurchaseError):
            services.save_order(user=self.purchasing, supplier=self.supplier, warehouse=self.wh, order_date=TODAY, expected_date=None,
                                discount_amount=0, tax_rate=0, notes="", lines=[])
        with self.assertRaises(PurchaseError):
            services.save_order(user=self.purchasing, supplier=self.supplier, warehouse=self.wh, order_date=TODAY, expected_date=None,
                                discount_amount=0, tax_rate=0, notes="", lines=[{"variant": self.item, "quantity": 1, "unit_cost": 1}] * 2)

    def test_missing_unit_conversion_is_reported(self):
        odd = make_product("Odd", base="pcs", purchase_unit=make_unit("bundle"))
        with self.assertRaises(PurchaseError):
            self.draft(variant=odd)

    def test_every_step_is_audited(self):
        self.approved()
        self.assertGreaterEqual(AuditLog.objects.filter(action="purchase").count(), 3)


class PaymentAndReturnTests(PurchaseBase):
    def received_order(self):
        po = self.approved()
        services.receive(po, self.inventory, [{"item": po.items.get(), "quantity": Decimal("2")}])
        return PurchaseOrder.objects.get(pk=po.pk)

    def test_payments_reduce_the_balance_and_cannot_exceed_it(self):
        po = self.received_order()
        self.assertEqual(po.balance_due, Decimal("2576.00"))
        services.record_payment(supplier=self.supplier, user=self.manager, amount=1000, method="cash", purchase_order=po)
        self.assertEqual(po.balance_due, Decimal("1576.00"))
        with self.assertRaises(PurchaseError):
            services.record_payment(supplier=self.supplier, user=self.manager, amount=2000, method="cash", purchase_order=po)
        with self.assertRaises(PurchaseError):
            services.record_payment(supplier=self.supplier, user=self.manager, amount=0, method="cash")
        services.record_payment(supplier=self.supplier, user=self.manager, amount=1576, method="bank_transfer", purchase_order=po)
        self.assertEqual(supplier_balance(self.supplier), 0)

    def test_nothing_is_owed_for_goods_not_yet_received(self):
        self.approved()
        self.assertEqual(supplier_balance(self.supplier), 0)
        with self.assertRaises(PurchaseError):
            services.record_payment(supplier=self.supplier, user=self.manager, amount=10, method="cash")

    def test_supplier_balance_annotation_matches(self):
        po = self.received_order()
        services.record_payment(supplier=self.supplier, user=self.manager, amount=500, method="cash", purchase_order=po)
        row = annotate_supplier_balance(Supplier.objects.all()).get(pk=self.supplier.pk)
        self.assertEqual(row.balance, Decimal("2076.00"))
        self.assertEqual(row.balance, supplier_balance(self.supplier))

    def test_purchase_return_removes_stock_and_credits_the_supplier(self):
        po = self.received_order()
        ret = services.create_return(supplier=self.supplier, warehouse=self.wh, user=self.manager, reason="Damaged", purchase_order=po,
                                     lines=[{"variant": self.item, "quantity": Decimal("1"), "unit_cost": Decimal("1200")}])
        self.assertEqual(on_hand(self.item), Decimal("24"))
        self.assertEqual(ret.credit_amount, Decimal("1200.00"))
        self.assertEqual(supplier_balance(self.supplier), Decimal("1376.00"))
        self.assertTrue(StockMovement.objects.filter(movement_type="supplier_return", quantity=-24).exists())

    def test_purchase_return_needs_the_stock(self):
        po = self.received_order()
        with self.assertRaises(InsufficientStock):
            services.create_return(supplier=self.supplier, warehouse=self.wh, user=self.manager, reason="x",
                                   lines=[{"variant": self.item, "quantity": Decimal("5"), "unit_cost": Decimal("1")}])
        self.assertEqual(on_hand(self.item), Decimal("48"))
        self.assertEqual(po.returns.count(), 0)


class PurchaseViewTests(PurchaseBase):
    def setUp(self):
        super().setUp()
        entity = create_business_entity(owner=self.manager, code="PUR", registered_name="Purchase business")
        self.store.business_entity = entity
        self.store.save(update_fields=["business_entity"])
        for user in (self.purchasing, self.inventory):
            BusinessEntityMembership.objects.create(user=user, business_entity=entity, role="administrator", is_active=True)
        for user in (self.manager, self.purchasing, self.inventory):
            assign_user_to_store(user, self.store)

    def test_foreign_order_and_warehouse_denied(self):
        po = self.draft()
        other = create_business_entity(owner=self.owner, code="OTHER", registered_name="Other business")
        branch, warehouse = make_store("OTHER", is_default=False, business_entity=other)
        assign_user_to_store(self.purchasing, branch)
        self.client.force_login(self.purchasing)
        response = self.client.post(reverse("purchases:order_create"), self.order_post(warehouse=warehouse.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(PurchaseOrder.objects.count(), 1)
        self.client.force_login(self.owner)
        assign_user_to_store(self.owner, self.store)
        for name in ("purchases:order_detail", "purchases:order_edit", "purchases:order_print"):
            self.assertEqual(self.client.get(reverse(name, args=[po.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("purchases:order_submit", args=[po.pk])).status_code, 404)
        po.refresh_from_db()
        self.assertEqual(po.status, "draft")

    def order_post(self, **extra):
        data = {"supplier": self.supplier.pk, "warehouse": self.wh.pk, "order_date": TODAY.isoformat(), "expected_date": "",
                "discount_amount": "0", "tax_rate": "0", "notes": "", "variant": [self.item.pk], "quantity": ["3"], "unit_cost": ["1000"]}
        data.update(extra)
        return data

    def test_role_permissions(self):
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse("purchases:order_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("purchases:order_create")).status_code, 403)
        self.client.force_login(self.inventory)  # may receive, not create
        self.assertEqual(self.client.get(reverse("purchases:order_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("purchases:order_create")).status_code, 403)

    def test_create_submit_approve_receive_through_the_views(self):
        self.client.force_login(self.purchasing)
        resp = self.client.post(reverse("purchases:order_create"), self.order_post())
        po = PurchaseOrder.objects.get()
        self.assertRedirects(resp, reverse("purchases:order_detail", args=[po.pk]))
        self.assertEqual(po.total, Decimal("3000.00"))
        self.client.post(reverse("purchases:order_submit", args=[po.pk]))
        self.client.post(reverse("purchases:order_approve", args=[po.pk]))  # purchasing staff cannot approve
        po.refresh_from_db()
        self.assertEqual(po.status, "pending")
        self.client.force_login(self.manager)
        self.client.post(reverse("purchases:order_approve", args=[po.pk]))
        po.refresh_from_db()
        self.assertEqual((po.status, po.approved_by), ("approved", self.manager))
        item = po.items.get()
        self.client.force_login(self.inventory)
        resp = self.client.post(reverse("purchases:order_receive", args=[po.pk]), {f"qty_{item.pk}": "3", "note": "complete"})
        self.assertEqual(resp.status_code, 302)
        po.refresh_from_db()
        self.assertEqual(po.status, "received")
        self.assertEqual(on_hand(self.item), Decimal("72"))

    def test_receive_view_shows_errors_without_changing_stock(self):
        po = self.approved()
        item = po.items.get()
        self.client.force_login(self.inventory)
        resp = self.client.post(reverse("purchases:order_receive", args=[po.pk]), {f"qty_{item.pk}": "9"})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "still to receive")
        self.assertEqual(on_hand(self.item), 0)

    def test_payment_and_return_views(self):
        po = self.approved()
        services.receive(po, self.inventory, [{"item": po.items.get(), "quantity": Decimal("2")}])
        self.client.force_login(self.manager)
        resp = self.client.post(reverse("purchases:payment_create") + f"?po={po.pk}",
                                {"amount": "100", "method": "cash", "paid_on": TODAY.isoformat()})
        self.assertEqual(resp.status_code, 302)
        resp = self.client.post(reverse("purchases:payment_create") + f"?po={po.pk}",
                                {"amount": "999999", "method": "cash", "paid_on": TODAY.isoformat()})
        self.assertEqual(resp.status_code, 200)
        resp = self.client.post(reverse("purchases:return_create"), {"supplier": self.supplier.pk, "warehouse": self.wh.pk, "reason": "Wrong item",
                                                                    "variant": [self.item.pk], "quantity": ["1"], "unit_cost": ["1200"]})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(on_hand(self.item), Decimal("24"))

    def test_draft_can_be_edited_and_pages_render(self):
        po = self.draft()
        self.client.force_login(self.purchasing)
        for name in ("purchases:order_detail", "purchases:order_edit", "purchases:order_print"):
            self.assertEqual(self.client.get(reverse(name, args=[po.pk])).status_code, 200, name)
        self.client.post(reverse("purchases:order_edit", args=[po.pk]), self.order_post(quantity=["5"]))
        po.refresh_from_db()
        self.assertEqual(po.items.get().quantity, Decimal("5.000"))
        for name in ("purchases:order_list", "purchases:return_list", "purchases:return_create"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
