from io import StringIO


from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.suppliers.models import Supplier
from apps.purchases.models import PurchaseOrder, GoodsReceipt
from apps.inventory.models import StockLevel
from . import test_inventory_overview_pilot as fixtures
from .action_registry import PURCHASES, PURCHASING_ACTIONS
from .entitlements import deployment_catalog, required_modules
from .models import CapabilityAction, ModuleResource, PageRoute, RegisteredPage, ResourceCapability
from .page_registry import BY_KEY
from .page_action_registry import page_for_action
from .store_purchasing import PAGES


@override_settings(ERP_STORE_PURCHASING_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True,
                   OTP_LOGIN_INTEGRATION_ENABLED=False)
class PurchasingTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules(PURCHASES, deployment_catalog()))
        self.pages, self.caps = {}, {}
        for key in PAGES:
            definition = BY_KEY[key]
            page, _ = RegisteredPage.objects.update_or_create(
                key=key, defaults={"module_id": definition.module, "label": definition.label, "is_active": True})
            for name in definition.routes:
                PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
            self.pages[key] = page
        for contract in PURCHASING_ACTIONS:
            resource, _ = ModuleResource.objects.get_or_create(
                module_id=contract.module, code=contract.resource, defaults={"name": contract.resource})
            action, _ = CapabilityAction.objects.get_or_create(
                code=contract.action, defaults={"name": contract.action})
            cap, _ = ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
            self.caps[contract.resource, contract.action] = (cap, page_for_action(contract.key))
        self.enter(self.staff)
        self.vendor = Supplier.objects.create(business_entity=self.business, name="Local supplier")
        self.foreign = Supplier.objects.create(business_entity=self.other, name="Foreign supplier")

    def enter(self, user):
        self.client.force_login(user)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})

    def allow(self, resource, action="view"):
        cap, key = self.caps[resource, action]
        JobPositionPageAccess.objects.update_or_create(
            position=self.position, page=self.pages[key], defaults={"is_allowed": True})
        return JobPositionCapability.objects.create(position=self.position, capability=cap)

    def tokens(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.content[:300])
        return dict(workspace_revision=response.context["revision"], version=response.context["version"])

    def test_directory_scope_and_permissions(self):
        home = reverse("stores:store_management")
        url = reverse("suppliers:supplier_list")
        create = reverse("suppliers:supplier_create")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("directory")
        self.assertContains(self.client.get(home), url)
        self.assertContains(self.client.get(url), self.vendor.name)
        self.assertNotContains(self.client.get(url, {"status": "inactive"}), self.vendor.name)
        self.assertNotContains(self.client.get(url), self.foreign.name)
        self.assertEqual(self.client.get(reverse("suppliers:supplier_detail", args=[self.foreign.pk])).status_code, 404)
        self.assertEqual(self.client.get(create).status_code, 403)
        self.allow("directory", "create")
        data = dict(self.tokens(create), name=self.foreign.name, payment_terms="cod")
        self.assertEqual(self.client.post(create, data).status_code, 302)
        obj = Supplier.objects.get(business_entity=self.business, name=self.foreign.name)
        self.assertTrue(obj.is_active)
        self.assertEqual(self.client.post(create, data).status_code, 200)
        detail = reverse("suppliers:supplier_detail", args=[obj.pk])
        toggle = reverse("suppliers:supplier_toggle", args=[obj.pk])
        edit = reverse("suppliers:supplier_edit", args=[obj.pk])
        self.allow("directory", "update")
        self.assertEqual(self.client.post(edit, dict(self.tokens(edit), name="New name", payment_terms="cod",
                                                      is_active="")).status_code, 302)
        obj.refresh_from_db()
        self.assertTrue(obj.is_active)
        self.assertEqual(obj.name, "New name")
        token = self.tokens(detail)
        self.assertEqual(self.client.post(toggle, token).status_code, 403)
        self.allow("directory", "status")
        self.assertRedirects(self.client.post(toggle, token), detail)
        obj.refresh_from_db()
        self.assertFalse(obj.is_active)
        self.foreign.refresh_from_db()
        self.assertTrue(self.foreign.is_active)

    def draft(self):
        self.allow("orders")
        self.allow("orders", "create")
        url = reverse("purchases:order_create")
        data = dict(self.tokens(url), supplier=self.vendor.pk, warehouse=self.warehouse.pk,
                    order_date="2026-12-27", discount_amount="0", tax_rate="0")
        data.update({"lines-TOTAL_FORMS": "1", "lines-INITIAL_FORMS": "0",
                     "lines-0-sku": self.variant.sku, "lines-0-quantity": "4", "lines-0-unit_cost": "5"})
        return url, data

    @override_settings(ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=True, ERP_STORE_INVENTORY_ENABLED=True)
    def test_serving_shortages_create_only_reviewed_supplier_drafts(self):
        import json
        from apps.catalog.models import Product, ProductVariant, RecipeIngredient, UnitOfMeasurement, UnitConversion

        source = self.variant.product
        case = UnitOfMeasurement.objects.create(name="Case", abbreviation="cs", business_entity=self.business)
        source.purchase_unit = case
        source.save()
        UnitConversion.objects.create(product=source, from_unit=case, to_unit=source.base_unit, factor=6)
        self.vendor.catalog_items.create(variant=self.variant, last_cost=15, lead_time_days=2)
        menu = Product.objects.create(business_entity=self.business, name="Latte", category=source.category,
                                      base_unit=source.base_unit, made_to_order=True)
        latte = ProductVariant.objects.create(product=menu, sku="LATTE", selling_price=100)
        RecipeIngredient.objects.create(product=menu, variant=self.variant, quantity=1)
        params = dict(menu=1, plan=1, warehouse=self.warehouse.pk, line=json.dumps(dict(id=latte.pk, qty=10)))
        self.assertNotContains(self.client.get(self.url, params), "Review purchases for shortages")
        self.allow("orders")
        self.allow("orders", "create")
        self.allow("directory")
        grant = self.allow("directory", "catalogue")
        plan = self.client.get(self.url, params)
        self.assertContains(plan, "Review purchases for shortages")
        url = plan.context["purchase_url"]
        self.assertEqual(self.client.get(url + "bad").status_code, 403)
        review = self.client.get(url)
        self.assertContains(review, "10 servings")
        self.assertContains(review, "1 cs = 6 pu")
        self.assertFalse(PurchaseOrder.objects.exists())
        row, = review.context["page_obj"]
        self.assertEqual((row["order"], row["buy"]), (7, 2))
        data = {"workspace_revision": review.context["revision"], f"line_{row['pk']}": row["offers"][0].token}
        stock = StockLevel.objects.filter(warehouse=self.warehouse, variant=self.variant)
        stock.update(quantity=5)
        changed = self.client.post(url, data)
        self.assertContains(changed, "plan changed")
        self.assertFalse(PurchaseOrder.objects.exists())
        row, = changed.context["page_obj"]
        self.assertEqual(row["buy"], 1)
        data[f"line_{row['pk']}"] = row["offers"][0].token
        self.assertEqual(self.client.post(url, data).status_code, 302)
        po = PurchaseOrder.objects.get()
        self.assertTrue(po.is_draft)
        self.assertEqual((po.warehouse, po.supplier, po.total), (self.warehouse, self.vendor, 15))
        self.assertEqual(po.items.get().unit, case)
        self.assertEqual(stock.get().quantity, 5)
        self.assertContains(self.client.post(url, data), "Covered by open orders")
        self.assertEqual(PurchaseOrder.objects.count(), 1)
        grant.delete()
        self.assertEqual(self.client.post(url, data).status_code, 403)

    @override_settings(ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=True, ERP_STORE_INVENTORY_ENABLED=True)
    def test_planning_checks_access_groups_drafts_and_rechecks_open_orders(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.catalog.models import ProductVariant, UnitOfMeasurement, UnitConversion

        self.allow("orders")
        self.allow("orders", "create")
        self.allow("directory")
        url = reverse("purchases:order_create") + f"?plan=1&location={self.warehouse.pk}"
        self.assertEqual(self.client.get(url).status_code, 403)
        grant = self.allow("directory", "catalogue")
        self.assertContains(self.client.get(self.url, {"monitor": "order"}), "Plan purchases")
        self.assertEqual(self.client.get(reverse("purchases:order_create"),
                                         {"plan": 1, "location": self.sibling_warehouse.pk}).status_code, 403)
        product = self.variant.product
        case = UnitOfMeasurement.objects.create(name="Case", abbreviation="cs", business_entity=self.business)
        product.purchase_unit = case
        product.min_stock_level = 16
        product.save()
        UnitConversion.objects.create(product=product, from_unit=case, to_unit=product.base_unit, factor=6)
        other = Supplier.objects.create(business_entity=self.business, name="Other supplier")
        for i, supplier in enumerate((self.vendor, self.vendor, other)):
            variant = self.variant if not i else ProductVariant.objects.create(
                product=product, sku=f"PLAN-{i}", name=f"Variant {i}", selling_price=8)
            supplier.catalog_items.create(variant=variant, last_cost=15, lead_time_days=2+i)
        result = self.client.get(url)
        self.assertContains(result, "Create supplier drafts")
        self.assertNotContains(result, self.foreign.name)
        data = {"workspace_revision": result.context["revision"]}
        for row in result.context["page_obj"]:
            self.assertEqual(row["buy"], 3)
            data[f"line_{row['pk']}"] = row["offers"][0].token
        self.assertEqual(len(data), 4)
        other.catalog_items.update(last_cost=20)
        self.assertContains(self.client.post(url, data), "plan changed")
        self.assertFalse(PurchaseOrder.objects.exists())
        other.catalog_items.update(last_cost=15)
        self.assertEqual(self.client.post(url, dict(data, workspace_revision="old")).status_code, 403)
        bad = {**data, f"line_{self.variant.pk}": "changed"}
        self.assertContains(self.client.post(url, bad), "plan changed")
        self.assertFalse(PurchaseOrder.objects.exists())
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(PurchaseOrder.objects.count(), 2)
        po = PurchaseOrder.objects.get(supplier=self.vendor)
        self.assertEqual(po.items.count(), 2)
        self.assertEqual(po.total, 90)
        self.assertEqual(po.expected_date, timezone.localdate() + timedelta(days=3))
        self.assertTrue(po.is_draft)
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 3)
        self.assertContains(self.client.post(url, data), "Covered by open orders")
        self.assertEqual(PurchaseOrder.objects.count(), 2)
        detail_url, submit, approve, receive = [reverse("purchases:order_" + suffix, args=[po.pk])
                                                 for suffix in ("detail", "submit", "approve", "receive")]
        self.allow("orders", "submit")
        self.assertEqual(self.client.post(submit, self.tokens(detail_url)).status_code, 302)
        self.enter(self.owner)
        self.assertEqual(self.client.post(approve, self.tokens(detail_url)).status_code, 302)
        self.enter(self.staff)
        self.allow("receipts")
        self.allow("receipts", "receive")
        key = f"{po.items.get(variant=self.variant).pk}-quantity"
        self.assertEqual(self.client.post(receive, {**self.tokens(receive), key: "2"}).status_code, 302)
        po.refresh_from_db()
        self.assertEqual(po.status, "partial")
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 15)
        po.expected_date = timezone.localdate() - timedelta(days=1)
        po.save(update_fields=["expected_date"])
        product.min_stock_level = 28
        product.save(update_fields=["min_stock_level"])
        current = self.client.get(url)
        line = next(r for r in current.context["page_obj"] if r["pk"] == self.variant.pk)
        self.assertEqual((line["incoming"], line["planned"], line["buy"]), (6, 0, 2))
        late = self.client.get(reverse("purchases:order_list"), {"delivery": "late", "q": self.variant.sku})
        self.assertContains(late, po.number)
        self.assertNotContains(late, PurchaseOrder.objects.get(supplier=other).number)
        detail = self.client.get(reverse("purchases:order_detail", args=[po.pk]))
        self.assertContains(detail, "Overdue")
        self.assertContains(detail, "Remaining")
        grant.delete()
        self.assertEqual(self.client.post(url, data).status_code, 403)

    @override_settings(ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=True, ERP_STORE_INVENTORY_ENABLED=True)
    def test_draft_stock_and_cost_choices(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.inventory.models import Batch, StockReservation
        from apps.catalog.models import UnitConversion, UnitOfMeasurement, ProductVariant

        url, data = self.draft()
        headers = {"HTTP_X_WORKSPACE_REVISION": data["workspace_revision"]}
        params = {"supplier": self.vendor.pk, "location": self.warehouse.pk}

        def choices(**kwargs):
            return self.client.get(url, {**params, **kwargs}, **headers)

        product = self.variant.product
        product.reorder_level = 9
        case = UnitOfMeasurement.objects.create(name="Case", abbreviation="cs", business_entity=self.business)
        product.purchase_unit = case
        product.save()
        UnitConversion.objects.create(product=product, from_unit=case, to_unit=product.base_unit, factor=6)
        empty = ProductVariant.objects.create(product=product, sku="EMPTY", name="Empty", selling_price=10)
        expired = Batch.objects.create(variant=self.variant, batch_number="Old",
                                       expiry_date=timezone.localdate() - timedelta(days=1))
        StockLevel.objects.create(variant=self.variant, warehouse=self.warehouse, batch=expired, quantity=50)
        StockReservation.objects.create(variant=self.variant, warehouse=self.warehouse, quantity=1,
                                        reference_type="hold", reference_id="test")
        self.vendor.catalog_items.create(variant=self.variant, last_cost="49.76")
        self.assertContains(self.client.get(url), "Add low stock")
        self.assertNotContains(self.client.get(url), 'type="checkbox"')
        low = choices(populate="low").json()["results"]
        self.assertEqual([i["sku"] for i in low], [self.variant.sku])
        self.assertIn("Available 2 pu", low[0]["label"])
        self.assertEqual(low[0]["quantity"], "2")
        self.assertEqual(low[0]["cost"], "")
        self.assertEqual([i["sku"] for i in choices(populate="out").json()["results"]], [empty.sku])
        self.allow("directory")
        catalogue = self.allow("directory", "catalogue")
        item = choices(lookup=self.variant.sku).json()["results"][0]
        self.assertEqual((item["cost"], item["unit"]), ("49.76", "cs"))
        self.assertEqual(choices(skus='["PIL-LOCAL"]').json()["results"][0], item)
        self.assertEqual(choices(lookup="", supplier=self.foreign.pk).status_code, 403)
        self.assertEqual(choices(populate="out", location=self.sibling_warehouse.pk).status_code, 403)
        self.assertEqual(choices(populate="low", location="").status_code, 403)
        self.assertEqual(self.client.get(url, {"populate": "low", **params}).status_code, 403)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(choices(populate="low").json()["results"], [])
        catalogue.delete()
        self.assertEqual(choices(lookup=self.variant.sku).json()["results"][0]["cost"], "")
        from .test_store_inventory import StoreInventoryTests
        StoreInventoryTests.grant_report(self, "stock", "view_cost")
        converted = choices(lookup=self.variant.sku).json()["results"][0]
        self.assertEqual((converted["source"], converted["cost"]), ("Product cost", "30"))
        self.page_grant.delete()
        self.assertEqual(choices(populate="out").status_code, 403)
        self.assertNotIn("Available", choices(lookup=self.variant.sku).json()["results"][0]["label"])

    def test_order_isolation_and_revocation(self):
        url, data = self.draft()
        listing = reverse("purchases:order_list")
        self.assertContains(self.client.get(listing), 'name="from"')
        self.assertEqual(self.client.get(listing, {"supplier": self.foreign.pk}).status_code, 403)
        response = self.client.get(url, {"lookup": "Pilot"}, HTTP_X_WORKSPACE_REVISION=data["workspace_revision"])
        self.assertEqual([r["sku"] for r in response.json()["results"]], [self.variant.sku])
        self.assertEqual(self.client.post(url, dict(data, workspace_revision="old")).status_code, 403)
        for extra in ({"warehouse": self.sibling_warehouse.pk}, {"supplier": self.foreign.pk},
                      {"lines-0-sku": "PIL-FOREIGN"}):
            self.assertEqual(self.client.post(url, {**data, **extra}).status_code, 200)
        self.assertFalse(PurchaseOrder.objects.exists())
        self.client.post(self.switch, {"branch": self.sibling.pk})
        self.assertEqual(self.client.post(url, data).status_code, 403)
        data.update(self.tokens(url), warehouse=self.sibling_warehouse.pk)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        po = PurchaseOrder.objects.get()
        self.assertEqual(po.warehouse, self.sibling_warehouse)
        detail = reverse("purchases:order_detail", args=[po.pk])
        cancel = reverse("purchases:order_cancel", args=[po.pk])
        grant = self.allow("orders", "cancel")
        token = self.tokens(detail)
        grant.delete()
        self.assertEqual(self.client.post(cancel, token).status_code, 403)
        self.client.post(self.switch, {"branch": self.branch.pk})
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.plan.modules.remove(PURCHASES)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_guide_follows_purchasing_actions(self):
        url = reverse("core:help_center")
        self.allow("orders")
        page = self.client.get(reverse("purchases:order_list"))
        self.assertContains(page, url + "?app=store")
        view_only = self.client.get(url)
        self.assertNotContains(view_only, "How do I clear a pending approval?")
        self.assertNotContains(view_only, "How do I create a purchase order")
        self.allow("orders", "create")
        self.allow("approvals", "approve")
        page = self.client.get(url)
        self.assertContains(page, "How do I create a purchase order")
        self.assertContains(page, "How do I clear a pending approval?")
        self.assertNotContains(page, "How do I receive a partial delivery?")

    def test_submit_independent_approval_and_partial_receiving(self):
        url, data = self.draft()
        self.assertEqual(self.client.post(url, data).status_code, 302)
        order = PurchaseOrder.objects.get()
        self.assertEqual(order.total, 20)
        detail, submit, approve, receive = [reverse("purchases:order_" + suffix, args=[order.pk])
                                             for suffix in ("detail", "submit", "approve", "receive")]
        self.assertEqual(self.client.post(submit, self.tokens(detail)).status_code, 403)
        self.allow("orders", "submit")
        self.allow("approvals", "approve")
        self.assertRedirects(self.client.post(submit, self.tokens(detail)), detail)

        def actions():
            from apps.stores.business_workspace_session import KEY
            response = self.client.get(reverse("core:notifications"), {
                "actions": 1, "revision": self.client.session[KEY]["revision"]})
            self.assertEqual(response.status_code, 200)
            return [row["url"] for row in response.json()["tasks"]]

        self.assertNotIn(detail, actions())
        self.assertEqual(self.client.post(approve, self.tokens(detail)).status_code, 403)
        self.enter(self.owner)
        self.assertIn(detail, actions())
        self.assertContains(self.client.get(detail), "Approve order")
        self.assertRedirects(self.client.post(approve, self.tokens(detail)), detail)
        self.assertNotIn(detail, actions())
        self.enter(self.staff)
        self.allow("receipts")
        self.assertEqual(self.client.get(receive).status_code, 403)
        self.assertNotIn(receive, actions())
        self.allow("receipts", "receive")
        self.assertIn(receive, actions())
        key = f"{order.items.get().pk}-quantity"
        body = {**self.tokens(receive), key: "2"}
        self.assertEqual(self.client.post(receive, {**body, key: "5"}).status_code, 200)
        self.assertFalse(GoodsReceipt.objects.exists())
        response = self.client.post(receive, body)
        receipt = GoodsReceipt.objects.get()
        self.assertRedirects(response, reverse("purchases:receipt_detail", args=[receipt.pk]))
        self.assertContains(self.client.get(reverse("purchases:receipt_list")), receipt.number)
        self.assertEqual(self.client.post(receive, body).status_code, 403)
        order.refresh_from_db()
        self.assertEqual(order.status, "partial")
        self.assertEqual(self.client.post(receive, {**self.tokens(receive), key: "2"}).status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.status, "received")
        self.assertEqual(order.balance_due, 20)
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 7)
        self.assertEqual(self.client.get(receive).status_code, 403)

    def test_prepare_only_previews(self):
        for name, expected in (("suppliers", "1 pages, 7 actions"), ("purchases", "5 pages, 14 actions")):
            output = StringIO()
            call_command("prepare_store_" + name, stdout=output)
            self.assertIn(expected + ", 0 changes. No grants assigned.", output.getvalue())

    def test_receiving_tracks_expiry_only_for_delivered_tracked_items(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.purchases import services
        from apps.inventory.selectors import expiring_levels

        url, data = self.draft()
        self.assertEqual(self.client.post(url, data).status_code, 302)
        po = PurchaseOrder.objects.get()
        services.submit(po, self.staff)
        services.approve(po, self.owner)
        self.allow("receipts")
        self.allow("receipts", "receive")
        receive = reverse("purchases:order_receive", args=[po.pk])
        prefix = str(po.items.get().pk)
        product = self.variant.product
        page = self.client.get(receive)
        self.assertNotContains(page, f'name="{prefix}-expiry"')
        self.assertNotContains(page, f'name="{prefix}-batch"')
        product.track_batches = True
        product.save()
        page = self.client.get(receive)
        self.assertContains(page, f'name="{prefix}-batch"')
        self.assertNotContains(page, f'name="{prefix}-expiry"')
        expiry = timezone.localdate() + timedelta(days=10)
        body = {**self.tokens(receive), prefix + "-quantity": "1", prefix + "-batch": "A", prefix + "-expiry": expiry.isoformat()}
        self.assertEqual(self.client.post(receive, body).status_code, 302)
        self.assertIsNone(StockLevel.objects.get(batch__batch_number="A").batch.expiry_date)
        from apps.catalog.models import Category
        category = Category.objects.create(business_entity=product.business_entity, name="Canned goods", code="CANS")
        product.category = category
        product.save(update_fields=["category"])
        category.require_expiry = True
        category.save(update_fields=["require_expiry"])
        product.refresh_from_db()
        self.assertTrue(product.track_expiry and product.track_batches)
        page = self.client.get(receive)
        self.assertContains(page, "Expiry required")
        self.assertContains(page, f'name="{prefix}-expiry"')
        self.assertContains(page, f'name="{prefix}-batch"')
        body = {**self.tokens(receive), prefix + "-quantity": "2", prefix + "-batch": "B"}
        self.assertContains(self.client.post(receive, body), "Enter the expiry date")
        self.assertEqual(GoodsReceipt.objects.count(), 1)
        body[prefix + "-expiry"] = expiry.isoformat()
        self.assertEqual(self.client.post(receive, body).status_code, 302)
        po.refresh_from_db()
        self.assertEqual(po.status, "partial")
        level = expiring_levels(warehouse_id=self.warehouse.pk).get(variant=self.variant)
        self.assertEqual((level.quantity, level.batch.expiry_date), (2, expiry))
        body.update(self.tokens(receive))
        body[prefix + "-quantity"] = "1"
        self.assertEqual(self.client.post(receive, body).status_code, 302)
        po.refresh_from_db()
        self.assertEqual(po.status, "received")
        self.assertEqual(GoodsReceipt.objects.latest("pk").items.get().expiry_date, expiry)
        level = expiring_levels(warehouse_id=self.warehouse.pk).get(variant=self.variant)
        self.assertEqual(level.batch.expiry_date, expiry)
        self.assertEqual(level.quantity, 3)

    def received(self):
        from apps.purchases import services
        url, data = self.draft()
        self.assertEqual(self.client.post(url, dict(data, discount_amount="4.00", tax_rate="10")).status_code, 302)
        po = PurchaseOrder.objects.get()
        services.submit(po, self.staff)
        services.approve(po, self.owner)
        services.receive(po, self.staff, [{"item": po.items.get(), "quantity": 4}])
        po.refresh_from_db()
        return po

    def test_quarantined_supplier_return_uses_selected_receipt(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.purchases import services
        url, data = self.draft()
        self.assertEqual(self.client.post(url, data).status_code, 302)
        po = PurchaseOrder.objects.get()
        services.submit(po, self.staff)
        services.approve(po, self.owner)
        product = self.variant.product
        product.track_expiry = True
        product.save()
        services.receive(po, self.staff, [{"item": po.items.get(), "quantity": 4,
                         "batch_number": "RET-1", "expiry_date": timezone.localdate() + timedelta(days=2)}])
        level = StockLevel.objects.get(variant=self.variant, batch__batch_number="RET-1")
        level.quarantined = 3
        level.save()
        self.allow("returns")
        self.allow("returns", "create")
        send = reverse("purchases:return_create") + f"?order={po.pk}"
        body = dict(self.tokens(send), line=f"{po.items.get().pk}-{level.batch_id}", quantity="2", reason="Return")
        self.assertContains(self.client.post(send, body), "quarantined stock")
        self.assertEqual(self.client.post(send, dict(body, source="quarantine")).status_code, 302)
        level.refresh_from_db()
        self.assertEqual((level.quantity, level.quarantined), (2, 1))

    def test_order_credit_payment_and_replay(self):
        from decimal import Decimal
        from apps.purchases.models import PurchaseReturn, PurchasePayment
        po = self.received()
        self.allow("payments")
        self.allow("returns")
        queue = reverse("purchases:payment_create")
        pay = queue + f"?order={po.pk}"
        send = reverse("purchases:return_create") + f"?order={po.pk}"
        self.assertContains(self.client.get(reverse("stores:store_management")), queue)
        self.assertContains(self.client.get(queue), po.number)
        self.assertContains(self.client.get(queue, {"balance": "unpaid"}), "Unpaid</span>")
        self.assertEqual(self.client.get(send).status_code, 403)
        data = dict(self.tokens(pay), amount="5", paid_on="2026-12-27", method="cash", reference="PAY01")
        self.assertEqual(self.client.post(pay, data).status_code, 403)
        self.allow("payments", "record")
        self.allow("returns", "create")
        body = dict(self.tokens(send), line=f"{po.items.get().pk}-0", quantity="1", reason="Damaged")
        self.assertEqual(self.client.post(send, dict(body, quantity="5")).status_code, 200)
        self.assertFalse(PurchaseReturn.objects.exists())
        response = self.client.post(send, body)
        self.assertEqual(response.status_code, 302, response.content[:300])
        ret = PurchaseReturn.objects.get()
        self.assertRedirects(response, reverse("purchases:return_detail", args=[ret.pk]))
        self.assertEqual(ret.credit_amount, Decimal("4.40"))
        self.assertEqual(self.client.post(send, body).status_code, 403)
        self.assertEqual(self.client.post(pay, data).status_code, 403)
        self.assertEqual(StockLevel.objects.get(variant=self.variant, warehouse=self.warehouse).quantity, 6)
        data.update(self.tokens(pay))
        self.assertEqual(self.client.post(pay, dict(data, amount="14")).status_code, 200)
        self.assertFalse(PurchasePayment.objects.exists())
        self.assertRedirects(self.client.post(pay, data), pay)
        self.assertEqual(self.client.post(pay, data).status_code, 403)
        self.assertEqual(po.balance_due, Decimal("8.20"))
        partial = self.client.get(queue, {"balance": "partial"})
        self.assertContains(partial, "8.20")
        self.assertContains(partial, "Partially paid</span>")
        self.assertContains(partial, "text-danger-emphasis")
        self.assertContains(partial, "text-success-emphasis")
        self.assertNotContains(self.client.get(queue, {"balance": "unpaid"}), po.number)
        PurchasePayment.objects.create(purchase_order=po, supplier=po.supplier, method="gcash", amount="8.20")
        settled = self.client.get(queue, {"balance": "paid"})
        self.assertContains(settled, "Paid in full</span>")
        self.assertContains(settled, "Cash</span>")
        self.assertContains(settled, "GCash</span>")
        self.client.post(self.switch, {"branch": self.sibling.pk})
        self.assertNotContains(self.client.get(queue), po.number)
        for url in (pay, send, reverse("purchases:return_detail", args=[ret.pk])):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_supplier_catalogue_is_private_and_unlink_preserves_product(self):
        self.allow("directory")
        url = reverse("suppliers:supplier_product_add", args=[self.vendor.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("directory", "catalogue")
        data = dict(self.tokens(url), sku=self.variant.sku, supplier_sku="V-100", last_cost="5")
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.allow("directory", "link")
        self.assertEqual(self.client.post(url, dict(data, sku="PIL-FOREIGN")).status_code, 200)
        self.assertFalse(self.vendor.catalog_items.exists())
        self.assertRedirects(self.client.post(url, data), url)
        response = self.client.get(url)
        self.assertContains(response, "V-100")
        link = response.context["page"][0]
        unlink = reverse("suppliers:supplier_product_delete", args=[link.pk])
        token = dict(workspace_revision=data["workspace_revision"], version=link.token)
        self.assertEqual(self.client.post(unlink, token).status_code, 403)
        self.allow("directory", "unlink")
        self.assertRedirects(self.client.post(unlink, token), url)
        self.assertFalse(self.vendor.catalog_items.exists())
        self.variant.refresh_from_db()

    def test_revision_clears_approval_and_print_requires_grant(self):
        from apps.purchases import services
        url, data = self.draft()
        self.client.post(url, data)
        po = PurchaseOrder.objects.get()
        services.submit(po, self.staff)
        services.approve(po, self.owner)
        detail, revise, printed = [reverse("purchases:order_" + name, args=[po.pk])
                                   for name in ("detail", "draft", "print")]
        self.assertEqual(self.client.get(printed).status_code, 403)
        self.allow("orders", "print")
        self.assertContains(self.client.get(printed), "Back to order")
        token = self.tokens(detail)
        self.assertEqual(self.client.post(revise, token).status_code, 403)
        self.allow("orders", "revise")
        self.assertRedirects(self.client.post(revise, token), detail)
        po.refresh_from_db()
        self.assertTrue(po.is_draft)
        self.assertIsNone(po.approved_by_id)
        self.assertIsNone(po.approved_at)
        self.assertEqual(self.client.post(revise, token).status_code, 403)
        services.submit(po, self.staff)
        self.enter(self.owner)
        self.assertContains(self.client.get(detail), "Approve order")


    def test_supplier_terms_and_document_filters_are_scoped(self):
        from django.utils import timezone
        po = self.received()
        self.allow("directory")
        self.allow("receipts")
        self.allow("payments")
        self.allow("returns")
        self.allow("returns", "create")
        url = reverse("suppliers:supplier_list")
        self.assertContains(self.client.get(url, {"terms": self.vendor.payment_terms}), self.vendor.name)
        self.assertNotContains(self.client.get(url, {"terms": "missing"}), self.vendor.name)
        queue = reverse("purchases:payment_create")
        self.assertContains(self.client.get(queue, {"balance": "due", "from": po.order_date}), po.number)
        self.assertNotContains(self.client.get(queue, {"balance": "settled"}), po.number)
        self.assertNotContains(self.client.get(queue, {"to": "2000-01-01"}), po.number)
        send = reverse("purchases:return_create")
        self.assertContains(self.client.get(send, {"location": self.warehouse.pk}), po.number)
        target = send + f"?order={po.pk}"
        body = dict(self.tokens(target), line=f"{po.items.get().pk}-0", quantity="1", reason="Damaged")
        self.assertEqual(self.client.post(target, body).status_code, 302)
        ret = po.returns.get()
        receipt = po.receipts.get()
        for url in (queue, send, reverse("purchases:receipt_list"), reverse("purchases:return_list"),
                    reverse("purchases:order_list")):
            self.assertEqual(self.client.get(url, {"supplier": self.foreign.pk}).status_code, 403)
            self.assertEqual(self.client.get(url, {"location": self.sibling_warehouse.pk}).status_code, 403)
            self.assertEqual(self.client.get(url + "?location=1&location=").status_code, 403)
        for route, number, day in (
            ("order_list", po.number, po.order_date),
            ("receipt_list", receipt.number, timezone.localdate(receipt.received_at)),
            ("return_list", ret.number, timezone.localdate(ret.created_at)),
        ):
            url = reverse("purchases:" + route)
            params = {"q": self.variant.sku, "supplier": self.vendor.pk, "location": self.warehouse.pk,
                      "from": day, "to": day}
            self.assertContains(self.client.get(url, params), number)
            self.assertNotContains(self.client.get(url, dict(params, to="invalid")), number)
            self.assertNotContains(self.client.get(url, dict(params, q="unmatched")), number)

    @override_settings(ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=True, ERP_STORE_INVENTORY_ENABLED=True)
    def test_document_postings_require_movement_access_and_never_repair_stock(self):
        from apps.inventory.models import StockMovement
        from .store_inventory import operation
        po = self.received()
        self.allow("receipts")
        self.allow("returns")
        self.allow("returns", "create")
        send = reverse("purchases:return_create") + f"?order={po.pk}"
        body = dict(self.tokens(send), line=f"{po.items.get().pk}-0", quantity="1", reason="Damaged")
        self.assertEqual(self.client.post(send, body).status_code, 302)
        urls = [reverse("purchases:receipt_detail", args=[po.receipts.get().pk]),
                reverse("purchases:return_detail", args=[po.returns.get().pk])]
        for url in urls:
            self.assertNotContains(self.client.get(url), "Inventory posting")
        definition, contracts = operation("inventory:movement_list", "GET")
        page, _ = RegisteredPage.objects.update_or_create(
            key=definition.key, defaults={"module": self.module, "label": definition.label, "is_active": True})
        for name in definition.routes:
            PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
        resource, _ = ModuleResource.objects.get_or_create(
            module=self.module, code=contracts[0].resource, defaults={"name": "Movements"})
        cap, _ = ResourceCapability.objects.update_or_create(
            resource=resource, action=CapabilityAction.objects.get(code="view"), defaults={"is_active": True})
        JobPositionPageAccess.objects.create(position=self.position, page=page, is_allowed=True)
        grant = JobPositionCapability.objects.create(position=self.position, capability=cap)
        for url in urls:
            self.assertContains(self.client.get(url), "Stock movements match")
        StockMovement.objects.filter(warehouse=self.warehouse, reference_type="receipt").update(quantity=1)
        self.assertContains(self.client.get(urls[0]), "Review the stock movements")
        self.assertContains(self.client.get(urls[1]), "Stock movements match")
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 6)
        grant.delete()
        self.assertNotContains(self.client.get(urls[0]), "Inventory posting")

    @override_settings(ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=True, ERP_STORE_INVENTORY_ENABLED=True)
    def test_lead_time_forecast_supplier_change_and_draft(self):
        from apps.inventory.models import StockMovement
        from .store_inventory import operation

        definition, contracts = operation("inventory:movement_list", "GET")
        page, _ = RegisteredPage.objects.update_or_create(
            key=definition.key, defaults={"module": self.module, "label": definition.label, "is_active": True})
        PageRoute.objects.update_or_create(route_name="inventory:movement_list", slug="", defaults={"page": page})
        contract = contracts[-1]
        resource, _ = ModuleResource.objects.get_or_create(
            module=self.module, code=contract.resource, defaults={"name": contract.resource})
        action, _ = CapabilityAction.objects.get_or_create(code="view", defaults={"name": "View"})
        cap, _ = ResourceCapability.objects.update_or_create(
            resource=resource, action=action, defaults={"is_active": True})
        for key, code in (("orders", "view"), ("orders", "create"), ("directory", "view"), ("directory", "catalogue")):
            self.allow(key, code)
        url = reverse("purchases:order_create") + f"?plan=1&location={self.warehouse.pk}"
        other = Supplier.objects.create(business_entity=self.business, name="Other supplier")
        self.vendor.catalog_items.create(variant=self.variant, last_cost=2, lead_time_days=2)
        slow = other.catalog_items.create(variant=self.variant, last_cost=3, lead_time_days=8)
        for warehouse, kind, qty in ((self.warehouse, "POS_SALE", -65), (self.warehouse, "CUSTOMER_RETURN", 5),
                                     (self.sibling_warehouse, "POS_SALE", -300)):
            StockMovement.objects.create(warehouse=warehouse, variant=self.variant,
                                         movement_type=getattr(StockMovement.Type, kind), quantity=qty, balance_after=3)
        po = PurchaseOrder.objects.create(warehouse=self.warehouse, supplier=self.vendor, status="partial")
        po.items.create(variant=self.variant, unit=self.variant.product.base_unit,
                        quantity=9, received_quantity=4, unit_cost=2)
        self.assertNotContains(self.client.get(url), "Smart purchase recommendations")
        JobPositionPageAccess.objects.update_or_create(
            position=self.position, page=page, defaults={"is_allowed": True})
        JobPositionCapability.objects.create(position=self.position, capability=cap)
        response = self.client.get(url)
        self.assertContains(response, "Smart purchase recommendations")
        row = response.context["page_obj"][0]
        self.assertEqual(row["daily"], 2)
        self.assertEqual([o.buy for o in row["offers"]], [24, 36])
        data = {"workspace_revision": response.context["revision"], f"line_{self.variant.pk}": row["offers"][1].token}
        slow.lead_time_days = 7
        slow.save()
        self.assertContains(self.client.post(url, data), "plan changed")
        slow.lead_time_days = 8
        slow.save()
        self.assertEqual(self.client.post(url, data).status_code, 302)
        draft = PurchaseOrder.objects.get(supplier=other)
        self.assertEqual(draft.items.get().quantity, 36)
        self.assertEqual(draft.total, 108)
        self.assertTrue(draft.is_draft)
        self.assertContains(self.client.get(url), "Covered by open orders")
        StockLevel.objects.filter(warehouse=self.warehouse, variant=self.variant).update(quantity=35)
        draft.delete()
        row = self.client.get(url).context["page_obj"][0]
        self.assertEqual([o.buy for o in row["offers"]], [4])
