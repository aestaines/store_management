from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from apps.accounts.business_access import create_business_entity
from apps.core.factories import make_product, make_store
from apps.core.testing import RoleTestCase
from apps.sales.models import Sale, SaleItem

from .models import Promotion
from .services import get_best_promotion


class PromotionBusinessTests(RoleTestCase):
    def setUp(self):
        self.a = create_business_entity(owner=self.owner, code="A", registered_name="Alpha")
        self.b = create_business_entity(owner=self.manager, code="B", registered_name="Beta")
        self.store, self.wh = make_store(business_entity=self.a)
        self.sibling, self.back = make_store("SECOND", is_default=False, business_entity=self.a)
        self.remote, self.other = make_store("OTHER", is_default=False, business_entity=self.b)
        self.owner.store = self.store
        self.owner.save(update_fields=["store"])
        self.client.force_login(self.owner)
        self.item = make_product("Local product", business_entity=self.a)
        self.outside = make_product("Foreign product", business_entity=self.b)
        self.today = timezone.localdate()
        self.fields = dict(discount_type="percent", discount_value=10, starts_on=self.today,
                           ends_on=self.today + timedelta(days=3))

    def offer(self, name, business, item):
        promo = Promotion.objects.create(name=name, business_entity=business, **self.fields)
        promo.products.add(item.product)
        return promo

    def best(self, store):
        return get_best_promotion(variant=self.item, store=store, unit_price=100)

    def test_global_offer_stays_in_one_business(self):
        promo = self.offer("Local deal", self.a, self.item)
        self.assertEqual(self.best(self.sibling)["promotion"], promo)
        self.assertIsNone(self.best(self.remote))
        promo.stores.add(self.store)
        self.assertIsNone(self.best(self.sibling))
        self.assertEqual(self.best(self.store)["discount"], Decimal("10"))

    def test_mixed_and_unassigned_offers_are_ignored(self):
        self.offer("Unassigned", None, self.item)
        mixed = self.offer("Mixed", self.a, self.item)
        mixed.products.add(self.outside.product)
        bad = self.offer("Mixed stores", self.a, self.item)
        bad.stores.add(self.store, self.remote)
        self.assertIsNone(self.best(self.store))
        self.assertEqual(list(self.client.get(reverse("promotions:list")).context["page_obj"]), [])

    def test_create_binds_workspace_and_rejects_other_business_choices(self):
        url = reverse("promotions:create")
        data = dict(self.fields, name="New offer", is_active="on", products=[self.item.product_id],
                    business_entity=self.b.pk)
        for invalid in ({"products": [self.outside.product_id]}, {"stores": [self.remote.pk]}):
            self.assertEqual(self.client.post(url, {**data, **invalid}).status_code, 200)
        self.assertFalse(Promotion.objects.exists())
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(Promotion.objects.get().business_entity_id, self.a.pk)

    def test_foreign_offer_cannot_be_viewed_or_changed(self):
        promo = self.offer("Another offer", self.b, self.outside)
        for action in ("detail", "edit", "toggle_status", "delete"):
            url = reverse("promotions:" + action, args=[promo.pk])
            self.assertEqual(self.client.post(url).status_code, 404)
        promo.refresh_from_db()
        self.assertTrue(promo.is_active)

    def test_report_and_exports_reject_outside_store(self):
        for action in ("report", "report_csv", "report_excel", "report_pdf"):
            url = reverse("promotions:" + action)
            self.assertEqual(self.client.get(url, {"store": self.remote.pk}).status_code, 403)

    def test_report_filters_sales_before_aggregation(self):
        promo = self.offer("Local offer", self.a, self.item)
        self.offer("Foreign offer", self.b, self.outside)
        for wh, qty in ((self.wh, 1), (self.back, 2), (self.other, 4), (self.wh, 8)):
            sale = Sale.objects.create(store=wh.store, warehouse=wh, subtotal=100, total=90)
            if qty == 8:
                Sale.objects.filter(pk=sale.pk).update(created_at=timezone.now() - timedelta(days=3))
            SaleItem.objects.create(sale=sale, variant=self.item, promotion=promo, quantity=qty,
                                    unit_price=100, gross_amount=100, net_amount=90, line_total=90,
                                    promotion_discount_amount=10)
        url = reverse("promotions:report")
        row, = self.client.get(url).context["page_obj"]
        self.assertEqual(row.quantity_sold, 11)
        filters = {"from": self.today.isoformat(), "store": self.store.pk}
        row, = self.client.get(url, filters).context["page_obj"]
        self.assertEqual((row.quantity_sold, row.transaction_count, row.sales_generated), (1, 1, 90))
        for action in ("report_csv", "report_excel", "report_pdf"):
            response = self.client.get(reverse("promotions:" + action), filters)
            self.assertEqual(response.status_code, 200)
            if action == "report_csv":
                self.assertContains(response, "Local offer,1,1,1")
                self.assertNotContains(response, "Foreign offer")
