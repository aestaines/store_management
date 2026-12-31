from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.inventory.models import StockCount, StockLevel, StockTransfer
from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.stores.business_workspace_session import KEY
from . import test_inventory_overview_pilot as fixtures
from .models import CapabilityAction, ModuleResource, PageRoute, RegisteredPage, ResourceCapability
from .store_inventory import EXPORT, ROUTES, operation


@override_settings(ERP_STORE_INVENTORY_ENABLED=True, ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=True,
                   ERP_BUSINESS_WORKSPACE_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
class StoreInventoryTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.pages, self.caps = {}, {}
        for route in sorted(ROUTES):
            definition, contracts = operation(route, "GET")
            page, _ = RegisteredPage.objects.update_or_create(
                key=definition.key, defaults={"module": self.module, "label": definition.label, "is_active": True})
            for name in definition.routes:
                PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
            self.pages[route] = page
            contract = contracts[-1]
            resource, _ = ModuleResource.objects.get_or_create(
                module=self.module, code=contract.resource, defaults={"name": contract.resource})
            action, _ = CapabilityAction.objects.get_or_create(
                code=contract.action, defaults={"name": contract.action})
            self.caps[route], _ = ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
        resource, _ = ModuleResource.objects.get_or_create(
            module=self.module, code="adjustments", defaults={"name": "Adjustments"})
        for code in ("request", "approve", "view"):
            action, _ = CapabilityAction.objects.get_or_create(code=code, defaults={"name": code})
            self.caps["adj_" + code], _ = ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
            self.pages["adj_" + code] = self.pages["inventory:adjust"]
        counts = self.caps["inventory:count_list"].resource
        for code in ("update", "apply", "cancel"):
            action, _ = CapabilityAction.objects.get_or_create(code=code, defaults={"name": code})
            self.caps[code], _ = ResourceCapability.objects.update_or_create(
                resource=counts, action=action, defaults={"is_active": True})
            self.pages[code] = self.pages["inventory:count_list"]
        transfers = self.caps["inventory:transfer_list"].resource
        for code in ("request", "approve", "dispatch", "receive"):
            action, _ = CapabilityAction.objects.get_or_create(code=code, defaults={"name": code})
            self.caps[code], _ = ResourceCapability.objects.update_or_create(
                resource=transfers, action=action, defaults={"is_active": True})
            self.pages[code] = self.pages["inventory:transfer_list"]
        self.client.force_login(self.staff)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})
        self.home = reverse("stores:store_management")

    def grant_tool(self, route):
        JobPositionPageAccess.objects.update_or_create(
            position=self.position, page=self.pages[route], defaults={"is_allowed": True})
        return JobPositionCapability.objects.create(position=self.position, capability=self.caps[route])

    def test_serving_plan_combines_shared_stock_and_options(self):
        import json
        from apps.catalog.menu import revision
        from apps.catalog.models import Product, ProductVariant, RecipeIngredient
        from apps.inventory.models import StockReservation

        source = self.variant.product
        groups = [{"name": "Size", "mode": "one", "choices": [{"name": "Large", "price": "0"}]},
                  {"name": "Extras", "mode": "many", "choices": [{"name": "Cream", "price": "0"}]}]
        def make(sku, choices):
            product = Product.objects.create(business_entity=self.business, name=sku, category=source.category,
                                             base_unit=source.base_unit, made_to_order=True, menu_groups=choices)
            RecipeIngredient.objects.create(product=product, variant=self.variant, quantity=1)
            return ProductVariant.objects.create(product=product, sku=sku, selling_price=100)

        tea = make("Tea", [])
        latte = make("Latte", groups)
        RecipeIngredient.objects.create(product=latte.product, variant=self.variant, group="Extras",
                                        choice="Cream", quantity=1)
        StockReservation.objects.create(warehouse=self.warehouse, variant=self.variant, quantity=1,
                                        reference_id="PLAN", reference_type="hold")
        params = dict(menu=1, plan=1, warehouse=self.warehouse.pk)
        tea_line = json.dumps(dict(id=tea.pk, qty=1))
        def plan(picks, version=revision(groups)):
            line = dict(id=latte.pk, qty=1, selection=dict(revision=version, picks=picks))
            return self.client.get(self.url, dict(params, line=[tea_line, json.dumps(line)]))

        response = plan([[0], [0]])
        self.assertContains(response, "1 ingredient short")
        self.assertNotContains(response, "Estimated ingredient cost")
        self.assertNotContains(response, "PIL-FOREIGN")
        row, = response.context["result"]["rows"]
        self.assertEqual((row["available"], row["needed"], row["shortage"]), (2, 3, 1))
        self.assertEqual(len(row["sources"]), 2)
        self.grant_report("stock", "view_cost")
        ready = plan([[0], []])
        self.assertContains(ready, "Enough stock")
        self.assertEqual(ready.context["result"]["total"], 10)
        self.assertIsNone(plan([[], []]).context["result"])
        self.assertIsNone(plan([[0], []], "stale").context["result"])
        for line in ("bad", json.dumps(dict(id=tea.pk, qty=-1)), json.dumps(dict(id=self.variant.pk, qty=1))):
            self.assertIsNone(self.client.get(self.url, dict(params, line=line)).context["result"])
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 3)

    def test_menu_availability_by_location(self):
        from apps.catalog.models import Product, ProductVariant, RecipeIngredient

        source = self.variant.product
        coffee = Product.objects.create(business_entity=self.business, name="Iced coffee",
                                        category=source.category, base_unit=source.base_unit,
                                        featured=True, made_to_order=True)
        ProductVariant.objects.create(product=coffee, sku="COFFEE", selling_price=100, is_default=True)
        self.assertContains(self.client.get(self.url), "?menu=1")
        self.assertContains(self.client.get(self.url, {"menu": 1}), "No recipe</span>")
        from apps.catalog.models import UnitOfMeasurement
        grams = UnitOfMeasurement.objects.create(name="Gram", abbreviation="g", business_entity=self.business)
        RecipeIngredient.objects.create(product=coffee, variant=self.variant, quantity=1,
                                        measure_unit=grams, measure_amount=100)
        params = {"menu": 1, "warehouse": self.warehouse.pk, "q": "coff", "featured": 1, "state": "low"}
        response = self.client.get(self.url, params)
        self.assertContains(response, "Iced coffee")
        self.assertContains(response, "100 g")
        self.assertContains(response, source.name)
        self.assertEqual(response.context["page"][0]["left"], 3)
        self.assertNotContains(response, reverse("inventory:adjust"))
        self.assertEqual(self.client.get(self.url, dict(params, warehouse=self.sibling_warehouse.pk)).status_code, 403)
        from apps.inventory.models import Batch
        lot = Batch.objects.create(variant=self.variant, batch_number="MENU-1")
        StockLevel.objects.filter(warehouse=self.warehouse, variant=self.variant).update(batch=lot, quarantined=3)
        self.assertNotContains(self.client.get(self.url, params), "Iced coffee")
        self.assertContains(self.client.get(self.url, dict(params, state="out")), "Sold out</span>")

    def test_recipe_margin_bands_and_local_purchase_costs(self):
        from apps.catalog.models import Product, ProductVariant, RecipeIngredient
        from apps.inventory.models import StockMovement
        source = self.variant.product
        coffee = Product.objects.create(business_entity=self.business, name="Coffee", category=source.category,
                                        base_unit=source.base_unit, made_to_order=True, featured=True, tax_type="exempt")
        RecipeIngredient.objects.create(product=coffee, variant=self.variant, quantity=1)
        for price in (4, 6, 10):
            ProductVariant.objects.create(product=coffee, name=f"Size {price}", sku=f"DRINK-{price}", selling_price=price)
        for cost in (1, 3, 5, 99):
            StockMovement.objects.create(variant=self.variant, quantity=1, balance_after=1, unit_cost=cost,
                                         warehouse=self.sibling_warehouse if cost == 99 else self.warehouse,
                                         movement_type=StockMovement.Type.PURCHASE_RECEIPT)
        params = dict(menu=1, warehouse=self.warehouse.pk, margin="low")
        hidden = self.client.get(self.url, params)
        self.assertEqual(len(hidden.context["page"]), 3)
        self.assertNotContains(hidden, "Ingredient cost changes")
        self.assertNotContains(hidden, "Target margin")
        self.grant_report("stock", "view_cost")
        page = self.client.get(self.url, params)
        self.assertContains(page, "Ingredient cost changes")
        self.assertContains(page, "Increased")
        row, = page.context["page"]
        self.assertEqual(row["estimate"]["price"], 6)
        self.assertEqual(row["changes"][0][1][0], 3)
        self.assertEqual(row["changes"][0][2][0], 5)
        self.assertEqual(len(self.client.get(self.url, dict(params, target=60)).context["page"]), 2)
        loss, = self.client.get(self.url, dict(params, margin="loss")).context["page"]
        self.assertEqual(loss["estimate"]["profit"], -1)

    def test_featured_shared_recipes_and_cost_access(self):
        from decimal import Decimal
        from apps.catalog.models import Product, ProductVariant, RecipeIngredient
        from apps.inventory.models import StockReservation

        self.branch.prices_include_tax = True
        self.branch.vat_rate = 12
        self.branch.save()
        source = self.variant.product
        groups = [{"name": "Size", "mode": "one", "choices": [
            {"name": "Large", "price": "12.00"}, {"name": "Small", "price": "2.00"}]}]
        latte = Product.objects.create(business_entity=self.business, name="Latte", category=source.category,
                                       base_unit=source.base_unit, made_to_order=True, featured=True,
                                       menu_groups=groups)
        for sku in ("LATTE-A", "LATTE-B"):
            ProductVariant.objects.create(product=latte, sku=sku, name=sku, selling_price=110)
        for size, amount in (("Large", 2), ("Small", 1)):
            RecipeIngredient.objects.create(product=latte, variant=self.variant, group="Size",
                                            choice=size, quantity=amount)
        params = dict(menu=1, featured=1, shared=1, warehouse=self.warehouse.pk)
        self.assertNotContains(self.client.get(self.url, params), "LATTE-A")
        tea = Product.objects.create(business_entity=self.business, name="Milk tea", category=source.category,
                                     base_unit=source.base_unit, made_to_order=True)
        ProductVariant.objects.create(product=tea, sku="TEA", selling_price=0, is_default=True)
        RecipeIngredient.objects.create(product=tea, variant=self.variant, quantity=1)
        StockReservation.objects.create(warehouse=self.warehouse, variant=self.variant, quantity=1,
                                        reference_id="ABC", reference_type="hold")
        response = self.client.get(self.url, dict(params, q=self.variant.sku))
        self.assertContains(response, "2 recipes")
        self.assertContains(response, "LATTE-A")
        self.assertNotContains(response, "Milk tea")
        self.assertNotContains(response, "Gross profit")
        self.assertEqual(response.context["page"][0]["left"], 2)
        query = dict(menu=1, ingredient=self.variant.pk, warehouse=self.warehouse.pk)
        grant = self.grant_report("stock", "view_cost")
        response = self.client.get(self.url, query)
        self.assertContains(response, "Milk tea")
        self.assertContains(response, "Gross profit")
        self.assertContains(response, "Size · Small")
        self.assertEqual(response.context["remaining"], 2)
        self.assertEqual(response.context["usage_count"], 2)
        estimates = [row["estimate"] for row in response.context["page"]]
        self.assertEqual(estimates[0]["net"], Decimal("100.00"))
        self.assertEqual(estimates[0]["cost"], Decimal("5.00"))
        self.assertEqual(estimates[0]["profit"], Decimal("95.00"))
        self.assertEqual(estimates[0]["margin"], Decimal("95.00"))
        self.assertIsNone(estimates[-1]["margin"])
        grant.delete()
        self.assertNotContains(self.client.get(self.url, query), "Gross profit")
        other = ProductVariant.objects.get(sku="PIL-FOREIGN")
        response = self.client.get(self.url, dict(query, ingredient=other.pk))
        self.assertNotContains(response, other.product.name)
        self.assertEqual(response.context["page"].paginator.count, 0)

    def test_stock_monitor_scope_permissions_and_availability(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.inventory.models import Batch, StockReservation, StockMovement
        from apps.core.utils import day_start

        self.assertContains(self.client.get(self.url), "?monitor=stock")
        today = timezone.localdate()
        def report(tab, **filters):
            return self.client.get(self.url, {"monitor": tab, **filters})

        product = self.variant.product
        product.reorder_level = 3
        product.save()
        for days, qty in ((-1, 90), (0, 2), (30, 1), (31, 1)):
            batch = Batch.objects.create(variant=self.variant, batch_number=f"LOT-{days}",
                                         expiry_date=today + timedelta(days=days))
            StockLevel.objects.create(warehouse=self.warehouse, variant=self.variant, batch=batch, quantity=qty)
        hold = StockReservation.objects.create(warehouse=self.warehouse, variant=self.variant, quantity=4,
                                               reference_type="hold", reference_id="1")
        response = report("low")
        self.assertContains(response, "PIL-LOCAL")
        self.assertNotContains(response, "PIL-FOREIGN")
        self.assertNotContains(response, "Net sold")
        self.assertNotContains(response, "Expired lots")
        row = response.context["page_obj"][0]
        self.assertEqual((row["available"], row["order"]), (3, 1))
        self.assertEqual(report("stock", warehouse=self.sibling_warehouse.pk).status_code, 403)
        self.assertEqual(report("stock", format="csv").status_code, 403)
        for tab in ("expired", "soon", "pending", "fast", "slow"):
            self.assertEqual(report(tab).status_code, 403)
        self.grant_tool("inventory:expiry")
        self.assertContains(report("expired"), "LOT--1")
        upcoming = report("soon")
        self.assertContains(upcoming, "LOT-0")
        self.assertContains(upcoming, "LOT-30")
        self.assertNotContains(upcoming, "LOT-31")
        grant = self.grant_tool("inventory:movement_list")
        self.assertContains(report("slow"), "PIL-LOCAL")
        for days, qty, wh in ((29, -35, self.warehouse), (30, -60, self.warehouse),
                              (1, 5, self.warehouse), (2, -99, self.sibling_warehouse)):
            move = StockMovement.objects.create(warehouse=wh, variant=self.variant, quantity=qty, balance_after=1,
                                                movement_type="pos_sale" if qty < 0 else "customer_return")
            StockMovement.objects.filter(pk=move.pk).update(created_at=day_start(today - timedelta(days=days)))
        fast = report("fast").context["page_obj"][0]
        self.assertEqual((fast["sold"], fast["order"]), (30, 11))
        grant.delete()
        self.assertEqual(report("fast").status_code, 403)
        hold.quantity = 7
        hold.save()
        self.assertContains(report("out"), "PIL-LOCAL")
        self.assertNotContains(report("out", q="absent"), "PIL-LOCAL")
        self.assertEqual(report("order").context["page_obj"][0]["order"], 4)
        self.page_grant.delete()
        self.assertEqual(report("stock").status_code, 403)

    def test_inventory_monitor_pending_transfer_scope(self):
        self.grant_tool("inventory:transfer_list")
        for state in ("pending", "in_transit", "completed", "cancelled"):
            StockTransfer.objects.create(from_warehouse=self.warehouse, to_warehouse=self.sibling_warehouse,
                                         number="TR-" + state, status=state)
        response = self.client.get(self.url, {"monitor": "pending"})
        self.assertContains(response, "TR-pending")
        self.assertContains(response, "TR-in_transit")
        self.assertNotContains(response, "TR-completed")
        self.assertNotContains(response, "TR-cancelled")

    def test_tools_are_independent_of_overview_and_require_both_grants(self):
        self.page_grant.delete()
        route = "inventory:movement_list"
        url = reverse(route)
        self.assertEqual(self.client.get(url).status_code, 403)
        grant = self.grant_tool(route)
        self.assertContains(self.client.get(self.home), url)
        response = self.client.get(url)
        self.assertContains(response, "Stock movements")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.client.get(url, {"warehouse": self.sibling_warehouse.pk}).status_code, 403)
        self.assertEqual(self.client.post(url).status_code, 403)
        grant.delete()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.grant_tool(route)
        JobPositionPageAccess.objects.filter(position=self.position, page=self.pages[route]).delete()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_branch_lists_cannot_start_or_apply_transactions(self):
        StockCount.objects.create(warehouse=self.warehouse, number="LOCAL-COUNT")
        StockCount.objects.create(warehouse=self.sibling_warehouse, number="SIBLING-COUNT")
        StockTransfer.objects.create(from_warehouse=self.warehouse, to_warehouse=self.sibling_warehouse,
                                     number="LOCAL-TRANSFER")
        for route, label in (("inventory:count_list", "LOCAL-COUNT"), ("inventory:transfer_list", "LOCAL-TRANSFER")):
            self.grant_tool(route)
            response = self.client.get(reverse(route))
            self.assertContains(response, label)
            self.assertNotContains(response, "SIBLING-COUNT")
            self.assertEqual(len(response.context["actions"]), 1)
            self.assertFalse(response.context["create_url"])
        for route in ("inventory:count_create", "inventory:transfer_create"):
            self.assertEqual(self.client.post(reverse(route)).status_code, 403)

    def test_expiry_export_requires_view_and_export(self):
        url = reverse("inventory:expiry")
        export = reverse(EXPORT)
        view = self.grant_tool("inventory:expiry")
        from apps.catalog.models import Category
        local = Category.objects.create(name="Expiry local", code="EXP1", business_entity=self.business)
        foreign = Category.objects.create(name="Expiry foreign", code="EXP1", business_entity=self.other)
        self.assertContains(self.client.get(url, {"category": local.pk}), local.name)
        self.assertEqual(self.client.get(url, {"category": foreign.pk}).status_code, 403)
        self.assertNotContains(self.client.get(url), export)
        self.assertEqual(self.client.get(export).status_code, 403)
        self.grant_tool(EXPORT)
        self.assertContains(self.client.get(url), export)
        self.assertEqual(self.client.get(export, {"format": "csv"}).status_code, 200)
        view.delete()
        self.assertEqual(self.client.get(export).status_code, 403)

    def test_expiry_correction_permissions_split_and_replay(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.inventory.models import Batch, StockMovement
        from apps.inventory.services import sellable_on_hand
        from apps.audit_logs.models import AuditLog

        product = self.variant.product
        product.track_expiry = True
        product.save()
        source = StockLevel.objects.get(variant=self.variant, warehouse=self.warehouse)
        url = reverse("inventory:adjust") + "?mode=expiry"
        detail = url + f"&level={source.pk}"
        report = reverse("inventory:expiry")
        self.grant_tool("inventory:expiry")
        self.assertNotContains(self.client.get(report), "Correct missing dates")
        self.assertEqual(self.client.get(url).status_code, 403)
        grant = self.grant_tool("inventory:adjust")
        self.assertContains(self.client.get(report), "Correct missing dates")
        listing = self.client.get(url)
        self.assertContains(listing, self.variant.sku)
        self.assertNotContains(listing, "View correction history")
        self.grant_tool("inventory:movement_list")
        self.assertContains(self.client.get(url + "&q=" + self.variant.sku), "View correction history")
        self.assertNotContains(listing, self.sibling_warehouse.name)
        response = self.client.get(detail)
        self.assertContains(response, "Verified quantity")
        data = dict(workspace_revision=self.client.session[KEY]["revision"], store=self.branch.pk,
                    version=response.context["version"], quantity="2", batch="LOT-1",
                    expiry=(timezone.localdate() - timedelta(days=1)).isoformat(), reason="Physical count")
        self.assertContains(self.client.post(detail, dict(data, quantity="4")), "remaining quantity")
        self.assertEqual(self.client.post(detail, dict(data, store=self.sibling.pk)).status_code, 403)
        self.assertFalse(Batch.objects.filter(batch_number="LOT-1").exists())
        self.assertRedirects(self.client.post(detail, data), url)
        self.assertContains(self.client.post(detail, data), "Stock changed")
        source.refresh_from_db()
        self.assertEqual(source.quantity, 1)
        self.assertEqual(sellable_on_hand(self.variant, self.warehouse), 1)
        changes = StockMovement.objects.filter(reference_type="expiry_correction")
        self.assertEqual(sorted(changes.values_list("quantity", flat=True)), [-2, 2])
        self.assertEqual(len(set(changes.values_list("reference_id", flat=True))), 1)
        self.assertTrue(AuditLog.objects.filter(user=self.staff, message__contains="Expiry correction").exists())
        data.update(version=self.client.get(detail).context["version"], quantity="1", batch="")
        grant.delete()
        self.assertEqual(self.client.post(detail, data).status_code, 403)
        self.grant_tool("inventory:adjust")
        self.assertRedirects(self.client.post(detail, data), url)
        self.assertNotContains(self.client.get(url), self.variant.sku)
        self.assertEqual(sum(StockLevel.objects.filter(variant=self.variant, warehouse=self.warehouse)
                             .values_list("quantity", flat=True)), 3)

    def test_expiry_correction_protects_shared_lots_and_rolls_back(self):
        from unittest.mock import patch
        from datetime import timedelta
        from django.utils import timezone
        from apps.inventory import services
        from apps.inventory.models import Batch, StockMovement, StockReservation

        self.grant_tool("inventory:expiry")
        self.grant_tool("inventory:adjust")
        product = self.variant.product
        product.track_expiry = True
        product.save()
        lot = Batch.objects.create(variant=self.variant, batch_number="SHARED")
        for level in StockLevel.objects.filter(variant=self.variant):
            level.batch = lot
            level.save()
        source = StockLevel.objects.get(variant=self.variant, warehouse=self.warehouse)
        url = reverse("inventory:adjust") + f"?mode=expiry&level={source.pk}"
        data = dict(workspace_revision=self.client.session[KEY]["revision"], store=self.branch.pk,
                    version=self.client.get(url).context["version"], quantity="2", batch="SHARED",
                    expiry=timezone.localdate().isoformat(), reason="Checked packaging")
        self.assertContains(self.client.post(url, data), "different or missing date")
        lot.refresh_from_db()
        self.assertIsNone(lot.expiry_date)
        data["batch"] = "NEW"
        count = StockCount.objects.create(warehouse=self.warehouse)
        self.assertContains(self.client.post(url, data), "Finish the open count")
        count.delete()
        held = StockReservation.objects.create(variant=self.variant, warehouse=self.warehouse, quantity=3,
                                               reference_type="hold", reference_id="1")
        past = (timezone.localdate() - timedelta(days=1)).isoformat()
        self.assertContains(self.client.post(url, dict(data, expiry=past)), "Resolve reservations")
        held.delete()
        original = services.post_movement

        def fail_credit(**kwargs):
            if kwargs["quantity"] > 0:
                raise services.StockError("Credit failed")
            return original(**kwargs)

        with patch.object(services, "post_movement", side_effect=fail_credit):
            self.assertContains(self.client.post(url, data), "Credit failed")
        source.refresh_from_db()
        self.assertEqual(source.quantity, 3)
        self.assertFalse(Batch.objects.filter(batch_number="NEW").exists())
        self.assertFalse(StockMovement.objects.filter(reference_type="expiry_correction").exists())
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(StockLevel.objects.get(warehouse=self.sibling_warehouse, batch=lot).quantity, 91)
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, batch=lot).quantity, 1)

    def dated_lot(self, days, quantity=4, warehouse=None):
        from datetime import timedelta
        from django.utils import timezone
        from apps.inventory.models import Batch
        batch = Batch.objects.create(variant=self.variant, batch_number=f"LOT-{days}",
                                     expiry_date=timezone.localdate() + timedelta(days=days))
        return StockLevel.objects.create(variant=self.variant, batch=batch, quantity=quantity,
                                         warehouse=warehouse or self.warehouse)

    def test_expiry_thumbnail_uses_product_when_variant_photo_missing(self):
        self.grant_tool("inventory:expiry")
        self.dated_lot(3)
        url = reverse("inventory:expiry")
        self.assertContains(self.client.get(url), "fa-box-open")
        product = self.variant.product
        product.image = "products/coffee.jpg"
        product.save(update_fields=["image"])
        self.assertContains(self.client.get(url), f'src="{product.image.url}"')
        self.variant.image = "variants/large.jpg"
        self.variant.save(update_fields=["image"])
        response = self.client.get(url)
        self.assertContains(response, f'src="{self.variant.image.url}"')
        self.assertContains(response, f'data-fallback-src="{product.image.url}"')
        self.assertContains(response, "product-thumbnails.js")

    def lot_data(self, url):
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        return dict(store=self.branch.pk, warehouse=self.warehouse.pk, token=page.context["token"],
                    workspace_revision=self.client.session[KEY]["revision"], quantity="2", note="Shelf check")

    def test_quarantine_release_permissions_replay_and_held_stock(self):
        from apps.inventory import services
        from apps.inventory.models import StockReservation, StockMovement
        self.grant_tool("inventory:expiry")
        self.grant_tool("adj_request")
        level = self.dated_lot(3, quantity=5)
        url = reverse("inventory:adjust") + f"?lot={level.pk}&quarantine=manage"
        self.assertEqual(self.client.get(url + "&mode=request").status_code, 403)
        self.grant_tool("inventory:adjust")
        data = dict(self.lot_data(url), action="isolate")
        hold = StockReservation.objects.create(variant=self.variant, warehouse=self.warehouse, quantity=7,
                                               reference_type="hold", reference_id="1")
        self.assertContains(self.client.post(url, data), "reserved for held sales")
        hold.delete()
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertContains(self.client.post(url, data), "batch changed")
        level.refresh_from_db()
        self.assertEqual((level.quantity, level.quarantined), (5, 2))
        self.assertEqual(services.available_for_sale(self.variant, self.warehouse), 6)
        self.assertContains(self.client.get(self.url, {"monitor": "quarantine"}), "LOT-3")
        self.assertContains(self.client.get(reverse("inventory:expiry"), {"status": "quarantine"}), "LOT-3")
        data = dict(self.lot_data(url), action="release", quantity="1")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        level.refresh_from_db()
        self.assertEqual((level.quantity, level.quarantined), (5, 1))
        self.assertFalse(StockMovement.objects.filter(batch=level.batch).exists())

    def test_quarantine_expired_disposal_needs_current_approval(self):
        from apps.inventory.models import StockAdjustment, StockMovement
        for key in ("inventory:expiry", "inventory:adjust", "adj_request"):
            self.grant_tool(key)
        level = self.dated_lot(-2)
        url = reverse("inventory:adjust") + f"?lot={level.pk}"
        manage = url + "&quarantine=manage"
        self.assertEqual(self.client.post(manage, dict(self.lot_data(manage), action="isolate")).status_code, 302)
        self.assertContains(self.client.post(manage, dict(self.lot_data(manage), action="release")), "cannot be released")
        self.assertContains(self.client.post(url, dict(self.lot_data(url), quantity="3")), "Exceeds")
        send = url + "&mode=request&source=quarantine"
        self.assertEqual(self.client.post(send, dict(self.lot_data(send), intent="submit")).status_code, 302)
        doc = StockAdjustment.objects.get()
        self.login_branch(self.owner, self.branch)
        self.assertEqual(self.decision(doc, "approve").status_code, 302)
        level.refresh_from_db()
        self.assertEqual((level.quantity, level.quarantined), (2, 0))
        self.assertEqual(StockMovement.objects.get(batch=level.batch).movement_type, "expired")

    def test_lot_pullout_never_spills_into_another_batch(self):
        from apps.inventory.models import StockAdjustment, StockMovement
        old = self.dated_lot(-1)
        today = self.dated_lot(0)
        soon = self.dated_lot(3)
        sibling = self.dated_lot(30, warehouse=self.sibling_warehouse)
        base = reverse("inventory:adjust") + "?lot="
        url = base + str(soon.pk)
        self.grant_tool("inventory:adjust")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.grant_tool("inventory:expiry")
        self.assertEqual(self.client.get(base + str(sibling.pk)).status_code, 404)
        self.assertContains(self.client.get(reverse("inventory:expiry")), url)
        self.assertContains(self.client.get(self.url, {"monitor": "soon"}), url)
        attrs = self.client.get(url).context["form"]["quantity"].field.widget.attrs
        self.assertEqual((attrs["min"], attrs["step"]), ("1", "1"))
        self.assertContains(self.client.get(base + str(today.pk)), "Expires today")
        data = self.lot_data(url)
        self.assertContains(self.client.post(url, dict(data, quantity=5)), "Exceeds the quantity")
        self.assertContains(self.client.post(url, dict(data, quantity="0.5")), "whole number")
        from apps.inventory.models import StockReservation
        hold = StockReservation.objects.create(variant=self.variant, warehouse=self.warehouse,
                                               quantity=10, reference_type="hold", reference_id="LOT")
        self.assertContains(self.client.post(url, data), "reserved stock")
        hold.delete()
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertContains(self.client.post(url, data), "already posted")
        soon.refresh_from_db()
        old.refresh_from_db()
        self.assertEqual((soon.quantity, old.quantity), (2, 4))
        doc = StockAdjustment.objects.get()
        movement = StockMovement.objects.get(reference_id=doc.key)
        self.assertEqual((movement.batch_id, movement.quantity, movement.movement_type), (soon.batch_id, -2, "adjustment"))
        self.assertEqual(doc.lines[0]["batch_number"], "LOT-3")

    def test_lot_expired_request_rechecks_balance_and_batch_on_approval(self):
        from apps.inventory.models import StockAdjustment, StockMovement
        self.grant_tool("inventory:expiry")
        self.grant_tool("adj_request")
        first = self.dated_lot(-9)
        expired = self.dated_lot(-2)
        url = reverse("inventory:adjust") + "?mode=request&lot=" + str(expired.pk)
        data = self.lot_data(url)
        self.assertEqual(self.client.post(url, dict(data, intent="submit")).status_code, 302)
        doc = StockAdjustment.objects.get()
        self.assertEqual(doc.status, "pending")
        self.assertFalse(StockMovement.objects.filter(reference_id=doc.key).exists())
        self.login_branch(self.owner, self.branch)
        StockLevel.objects.filter(pk=expired.pk).update(quantity=1)
        self.assertEqual(self.decision(doc, "approve").status_code, 302)
        doc.refresh_from_db()
        self.assertEqual(doc.status, "pending")
        StockLevel.objects.filter(pk=expired.pk).update(quantity=2)
        self.assertEqual(self.decision(doc, "approve").status_code, 302)
        movement = StockMovement.objects.get(reference_id=doc.key)
        self.assertEqual((movement.batch_id, movement.movement_type), (expired.batch_id, "expired"))
        first.refresh_from_db()
        expired.refresh_from_db()
        self.assertEqual((first.quantity, expired.quantity), (4, 0))

    def adjustment_data(self, url):
        page = self.client.get(url)
        self.assertContains(page, "Submit for approval")
        return {"store": self.branch.pk, "warehouse": self.warehouse.pk,
                "workspace_revision": self.client.session[KEY]["revision"], "adjustment_key": page.context["key"],
                "rows-TOTAL_FORMS": "1", "rows-INITIAL_FORMS": "0", "intent": "submit",
                "rows-0-variant": self.variant.pk, "rows-0-action": "add", "rows-0-quantity": "4",
                "rows-0-note": "Found box"}

    def decision(self, doc, decision, **extra):
        return self.client.post(reverse("inventory:adjust") + "?mode=history", {
            "key": doc.key, "store": self.branch.pk, "version": doc.updated_at.isoformat(),
            "workspace_revision": self.client.session[KEY]["revision"], "decision": decision, **extra})

    def test_waste_batch_review_cost_and_reservations(self):
        from apps.inventory.models import StockAdjustment, StockMovement, StockReservation
        url = reverse("inventory:adjust")
        monitor = url + "?mode=history&waste=1"
        select = url + "?mode=request&waste=1"
        self.assertEqual(self.client.get(select).status_code, 403)
        self.grant_tool("adj_request")
        other = self.dated_lot(13, warehouse=self.sibling_warehouse)
        self.assertEqual(self.client.get(select + f"&level={other.pk}").status_code, 404)
        lot = self.dated_lot(3)
        self.assertContains(self.client.get(select + "&q=LOT-3"), "LOT-3")
        create = select + f"&level={lot.pk}"
        data = dict(self.lot_data(create), measure=self.variant.product.base_unit_id, reason="spill", intent="submit")
        self.assertEqual(self.client.post(create, dict(data, reason="expired")).status_code, 200)
        self.assertFalse(StockAdjustment.objects.exists())
        self.assertEqual(self.client.post(create, data).status_code, 302)
        self.assertContains(self.client.post(create, data), "already saved")
        doc = StockAdjustment.objects.get()
        self.assertContains(self.client.get(monitor), "Spillage")
        self.assertNotContains(self.client.get(monitor), "Estimated loss")
        self.assertNotContains(self.client.get(monitor + "&reason=expired"), doc.reference)
        self.grant_tool("adj_approve")
        self.assertEqual(self.decision(doc, "approve").status_code, 403)
        self.login_branch(self.owner, self.branch)
        hold = StockReservation.objects.create(variant=self.variant, warehouse=self.warehouse,
                                               quantity=7, reference_type="hold", reference_id="WASTE")
        self.decision(doc, "approve")
        doc.refresh_from_db()
        self.assertEqual(doc.status, "pending")
        self.assertFalse(StockMovement.objects.filter(reference_id=doc.key).exists())
        hold.delete()
        self.decision(doc, "approve")
        self.decision(doc, "approve")
        movement = StockMovement.objects.get(reference_id=doc.key)
        self.assertEqual((movement.batch_id, movement.quantity, movement.movement_type), (lot.batch_id, -2, "damaged"))
        self.login_branch(self.staff, self.branch)
        self.grant_report("stock", "view_cost")
        page = self.client.get(monitor)
        self.assertContains(page, "Estimated loss")
        self.assertEqual(page.context["total"], 10)
        self.assertEqual(self.client.get(monitor + "&end=2000-01-01").context["total"], 0)
        self.assertContains(self.client.get(url + "?mode=history&q=" + doc.key), "Wastage · Spillage")

    def test_waste_custom_reason_pdf_and_packed_limit(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.inventory.models import StockAdjustment, WasteReason
        self.grant_tool("adj_request")
        lot = self.dated_lot(8)
        url = reverse("inventory:adjust")
        create = url + f"?mode=request&waste=1&level={lot.pk}"
        monitor = url + "?mode=history&waste=1"
        data = self.lot_data(create)
        change = dict(workspace_revision=data["workspace_revision"], store=self.branch.pk,
                      decision="add_reason", label="Counter sample")
        self.assertEqual(self.client.post(monitor, change).status_code, 403)
        self.grant_tool("adj_approve")
        self.assertEqual(self.client.post(monitor, change).status_code, 302)
        reason = WasteReason.objects.get(branch=self.branch)
        data.update(reason=f"local_{reason.pk}", intent="submit", measure=self.variant.product.base_unit_id)
        StockLevel.objects.filter(pk=lot.pk).update(packed=3)
        self.assertEqual(self.client.post(create, data).status_code, 200)
        self.assertFalse(StockAdjustment.objects.exists())
        StockLevel.objects.filter(pk=lot.pk).update(packed=0)
        pdf = b"%PDF-1.4\n%%EOF"
        data["evidence"] = SimpleUploadedFile("loss.pdf", pdf)
        self.assertEqual(self.client.post(create, data).status_code, 302)
        doc = StockAdjustment.objects.get()
        self.assertEqual(self.client.get(url + "?mode=history&evidence=" + str(doc.key)).content, pdf)
        self.assertContains(self.client.get(monitor), "Counter sample")

    def test_waste_expired_lot_quarantine_and_rejection(self):
        from apps.inventory.models import StockAdjustment, StockMovement
        self.grant_tool("adj_request")
        lot = self.dated_lot(-3)
        create = reverse("inventory:adjust") + f"?mode=request&waste=1&level={lot.pk}"
        data = dict(self.lot_data(create), measure=self.variant.product.base_unit_id, reason="expired", intent="submit")
        self.assertEqual(self.client.post(create, data).status_code, 302)
        doc = StockAdjustment.objects.get()
        StockLevel.objects.filter(pk=lot.pk).update(quarantined=3)
        self.login_branch(self.owner, self.branch)
        self.decision(doc, "approve")
        self.decision(doc, "reject", remarks="Already isolated")
        doc.refresh_from_db()
        self.assertEqual(doc.status, "rejected")
        self.assertFalse(StockMovement.objects.filter(reference_id=doc.key).exists())

    def test_waste_measured_loss_without_batch(self):
        from decimal import Decimal
        from apps.catalog.models import UnitConversion, UnitOfMeasurement
        from apps.inventory.models import StockAdjustment, StockMovement
        self.grant_tool("adj_request")
        lot = StockLevel.objects.get(variant=self.variant, warehouse=self.warehouse)
        unit = UnitOfMeasurement.objects.create(business_entity=self.business, name="Grams", abbreviation="g")
        rule = UnitConversion.objects.create(product=self.variant.product, from_unit=self.variant.product.base_unit,
                                             to_unit=unit, factor=1000)
        url = reverse("inventory:adjust") + f"?mode=request&waste=1&level={lot.pk}"
        data = dict(self.lot_data(url), measure=f"{unit.pk}:1000:1", reason="preparation",
                    intent="submit", quantity="100")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        doc = StockAdjustment.objects.get()
        self.assertEqual(doc.lines[0]["target"]["loss"], "0.50")
        self.login_branch(self.owner, self.branch)
        UnitConversion.objects.filter(pk=rule.pk).update(factor=500)
        self.decision(doc, "approve")
        self.assertFalse(StockMovement.objects.filter(reference_id=doc.key).exists())
        UnitConversion.objects.filter(pk=rule.pk).update(factor=1000)
        self.decision(doc, "approve")
        lot.refresh_from_db()
        self.assertEqual(lot.quantity, Decimal("2.900"))

    def test_adjustment_draft_review_and_once_only_post(self):
        from apps.inventory.models import StockAdjustment, StockMovement
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        from io import BytesIO
        url = reverse("inventory:adjust")
        create = url + "?mode=request"
        history = url + "?mode=history"
        self.assertEqual(self.client.get(create).status_code, 403)
        self.grant_tool("adj_request")
        self.assertRedirects(self.client.get(url), history, fetch_redirect_response=False)
        data = self.adjustment_data(create)
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertEqual(self.client.post(create, dict(data, warehouse=self.sibling_warehouse.pk)).status_code, 403)
        image = BytesIO()
        Image.new("RGB", (16, 16)).save(image, "PNG")
        photo = SimpleUploadedFile("evidence.png", image.getvalue())
        self.assertEqual(self.client.post(create, dict(data, intent="draft", photo=photo)).status_code, 302)
        doc = StockAdjustment.objects.get()
        self.assertEqual(doc.status, "draft")
        self.assertContains(self.client.get(create + "&draft=" + doc.key), "Found box")
        self.assertEqual(self.client.get(history + "&photo=" + doc.key)["Content-Type"], "image/jpeg")
        self.assertContains(self.client.get(history + "&q=Found"), doc.reference)
        self.assertEqual(self.decision(doc, "submit").status_code, 302)
        doc.refresh_from_db()
        self.assertEqual(doc.status, "pending")
        self.assertEqual(self.decision(doc, "approve").status_code, 403)
        self.grant_tool("adj_approve")
        self.assertEqual(self.decision(doc, "approve").status_code, 403)
        self.assertFalse(StockMovement.objects.filter(reference_id=doc.key).exists())
        self.login_branch(self.owner, self.branch)
        self.assertContains(self.client.get(self.home), "Stock adjustments awaiting your review")
        self.assertContains(self.client.get(history), "Found box")
        self.assertEqual(self.decision(doc, "approve", remarks="Verified").status_code, 302)
        self.assertEqual(self.decision(doc, "approve").status_code, 302)
        doc.refresh_from_db()
        self.assertEqual(doc.status, "approved")
        self.assertEqual(doc.reviewer, self.owner)
        self.assertEqual(StockMovement.objects.filter(reference_id=doc.key).count(), 1)
        self.assertEqual(StockLevel.objects.get(variant=self.variant, warehouse=self.warehouse).quantity, 7)
        self.login_branch(self.staff, self.branch)
        self.assertContains(self.client.get(self.home), "Decisions on your stock adjustments")
        self.assertContains(self.client.get(history + "&queue=unread"), "Verified")
        self.assertEqual(self.decision(doc, "acknowledge").status_code, 302)
        self.assertNotContains(self.client.get(history + "&queue=unread"), doc.reference)

    def test_adjustment_cancel_reject_and_rollback(self):
        from apps.inventory.models import StockAdjustment, StockMovement
        self.grant_tool("adj_request")
        url = reverse("inventory:adjust") + "?mode=request"
        data = self.adjustment_data(url)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        first = StockAdjustment.objects.get()
        self.assertEqual(self.decision(first, "cancel").status_code, 302)
        first.refresh_from_db()
        self.assertEqual(first.status, "cancelled")
        data = self.adjustment_data(url)
        data.update({"rows-TOTAL_FORMS": "2", "rows-1-variant": self.variant.pk, "rows-1-action": "remove",
                     "rows-1-quantity": "100", "rows-1-note": "Short"})
        self.assertEqual(self.client.post(url, data).status_code, 302)
        doc = StockAdjustment.objects.get(status="pending")
        self.login_branch(self.staff, self.sibling)
        self.assertIn(self.decision(doc, "approve", store=self.sibling.pk).status_code, (403, 404))
        self.login_branch(self.owner, self.branch)
        self.assertEqual(self.decision(doc, "approve").status_code, 302)
        self.assertEqual(self.decision(doc, "reject").status_code, 302)
        doc.refresh_from_db()
        self.assertEqual(doc.status, "pending")
        self.assertFalse(StockMovement.objects.filter(reference_id=doc.key).exists())
        self.assertEqual(StockLevel.objects.get(variant=self.variant, warehouse=self.warehouse).quantity, 3)
        self.assertEqual(self.decision(doc, "reject", remarks="Recount").status_code, 302)
        doc.refresh_from_db()
        self.assertEqual(doc.status, "rejected")

    def test_adjustment_draft_edit_stale_version_and_visibility(self):
        from apps.inventory.models import StockAdjustment
        create = reverse("inventory:adjust") + "?mode=request"
        history = reverse("inventory:adjust") + "?mode=history"
        grant = self.grant_tool("adj_request")
        data = self.adjustment_data(create)
        data["intent"] = "draft"
        self.assertEqual(self.client.post(create, data).status_code, 302)
        doc = StockAdjustment.objects.get()
        self.login_branch(self.owner, self.branch)
        self.assertEqual(self.client.get(history).context["page_obj"].paginator.count, 0)
        self.login_branch(self.staff, self.branch)
        data.update({"workspace_revision": self.client.session[KEY]["revision"],
                     "draft_version": doc.updated_at.isoformat(), "rows-0-note": "Recounted"})
        self.assertEqual(self.client.post(create, data).status_code, 302)
        self.assertContains(self.client.post(create, dict(data, intent="submit")), "draft changed")
        doc.refresh_from_db()
        self.assertEqual(doc.lines[0]["note"], "Recounted")
        self.assertEqual(doc.status, "draft")
        grant.delete()
        self.assertEqual(self.decision(doc, "submit").status_code, 403)
        self.grant_tool("adj_view")
        self.assertContains(self.client.get(history), doc.reference)
        self.assertEqual(self.client.post(create, data).status_code, 403)
        self.assertEqual(self.decision(doc, "approve").status_code, 403)

    def test_adjustment_worksheet_search_scope_and_atomic_post(self):
        from apps.catalog.models import ProductBarcode, ProductVariant
        from apps.inventory.models import StockMovement
        self.grant_tool("inventory:adjust")
        url = reverse("inventory:adjust")
        other = ProductVariant.objects.create(product=self.variant.product, sku="ALT-001",
                                              name="Second", selling_price=10)
        ProductBarcode.objects.create(variant=other, code="99881122")
        StockLevel.objects.create(variant=other, warehouse=self.warehouse, quantity=2)
        page = self.client.get(url)
        self.assertContains(page, "adjust-search")
        self.assertNotContains(page, self.sibling_warehouse.name)
        def search(q, warehouse=None):
            return self.client.get(url, {"lookup": q, "warehouse": warehouse or self.warehouse.pk})
        self.assertEqual(search("99881122").json()["items"][0]["id"], other.pk)
        self.assertEqual(search(self.variant.sku).json()["items"][0]["stock"], "3")
        self.assertEqual(search("Pilot foreign").json()["items"], [])
        self.assertEqual(search("ALT", self.sibling_warehouse.pk).status_code, 403)
        self.grant.delete()
        self.assertEqual(search(self.variant.sku).json()["items"][0]["stock"], "")
        data = {"store": self.branch.pk, "warehouse": self.warehouse.pk,
                "workspace_revision": self.client.session[KEY]["revision"], "adjustment_key": page.context["key"],
                "rows-TOTAL_FORMS": "2", "rows-INITIAL_FORMS": "0",
                "rows-0-variant": self.variant.pk, "rows-0-action": "add", "rows-0-quantity": "4",
                "rows-0-note": "Found", "rows-1-variant": other.pk, "rows-1-action": "damaged",
                "rows-1-quantity": "10", "rows-1-note": "Damaged box"}
        response = self.client.post(url, data)
        self.assertContains(response, "Not enough stock")
        self.assertContains(response, "Damaged box")
        def balance(item):
            return StockLevel.objects.get(variant=item, warehouse=self.warehouse).quantity
        self.assertEqual(balance(self.variant), 3)
        self.assertFalse(StockMovement.objects.filter(reference_type="stock_adjustment").exists())
        data["rows-1-quantity"] = "1"
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertContains(self.client.post(url, data), "already posted")
        self.assertEqual((balance(self.variant), balance(other)), (7, 1))
        self.assertEqual(StockMovement.objects.filter(reference_id=data["adjustment_key"]).count(), 2)

    def test_worksheet_expiry_and_quantity_rules(self):
        product = self.variant.product
        product.track_expiry = True
        product.save()
        self.grant_tool("inventory:adjust")
        url = reverse("inventory:adjust")
        page = self.client.get(url, {"variant": self.variant.pk})
        self.assertTrue(page.context["initial"]["expiry"])
        data = {"store": self.branch.pk, "warehouse": self.warehouse.pk,
                "workspace_revision": self.client.session[KEY]["revision"], "adjustment_key": page.context["key"],
                "rows-TOTAL_FORMS": "1", "rows-INITIAL_FORMS": "0",
                "rows-0-variant": self.variant.pk, "rows-0-action": "add", "rows-0-quantity": "2",
                "rows-0-note": "Count correction"}
        self.assertContains(self.client.post(url, data), "expiry date is required")
        data["rows-0-expiry_date"] = "2031-01-01"
        self.assertContains(self.client.post(url, {**data, "rows-0-quantity": "0.5"}), "whole number")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        added = StockLevel.objects.get(variant=self.variant, warehouse=self.warehouse, batch__isnull=False)
        self.assertEqual((added.quantity, str(added.batch.expiry_date)), (2, "2031-01-01"))

    def test_adjustment_rechecks_scope_and_revocation(self):
        route = "inventory:adjust"
        url = reverse(route)
        grant = self.grant_tool(route)
        response = self.client.get(url)
        self.assertContains(response, "workspace_revision")
        self.assertNotContains(response, self.sibling_warehouse.name)
        self.assertNotContains(response, "Pilot foreign product")
        data = {"store": self.branch.pk, "warehouse": self.warehouse.pk, "variant": self.variant.pk,
                "action": "add", "quantity": "2", "note": "Count correction",
                "workspace_revision": self.client.session[KEY]["revision"]}
        self.assertEqual(self.client.post(url, dict(data, workspace_revision="old")).status_code, 403)
        self.assertEqual(self.client.post(url, dict(data, warehouse=self.sibling_warehouse.pk)).status_code, 200)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        grant.delete()
        self.assertEqual(self.client.post(url, data).status_code, 403)
        levels = StockLevel.objects.filter(variant=self.variant)
        self.assertEqual(levels.get(warehouse=self.warehouse).quantity, 5)
        self.assertEqual(levels.get(warehouse=self.sibling_warehouse).quantity, 91)

    @override_settings(DEBUG=True, APP_ENV="test")
    def test_setup_does_not_grant_staff_access(self):
        route = "inventory:movement_list"
        cap = self.caps[route]
        ResourceCapability.objects.filter(pk=cap.pk).update(is_active=False)
        RegisteredPage.objects.filter(pk=self.pages[route].pk).update(is_active=False)
        call_command("prepare_store_inventory", stdout=StringIO())
        cap.refresh_from_db()
        self.assertFalse(cap.is_active)
        if str(connection.settings_dict.get("HOST") or "").lower() in {"", "localhost", "127.0.0.1", "::1"}:
            call_command("prepare_store_inventory", apply=True, stdout=StringIO())
            cap.refresh_from_db()
            self.assertTrue(cap.is_active)
            self.assertEqual(self.client.get(reverse(route)).status_code, 403)
        self.grant_tool(route)
        ResourceCapability.objects.filter(pk=cap.pk).update(is_active=False)
        with self.assertRaises(CommandError):
            call_command("prepare_store_inventory", stdout=StringIO())

    def request_stock(self, quantity=2, approve=True):
        self.grant_tool("inventory:transfer_list")
        self.grant_tool("request")
        self.client.post(self.switch, {"branch": self.sibling.pk})
        url = reverse("inventory:transfer_create") + "?mode=request"
        response = self.client.get(url)
        self.assertContains(response, "Send request")
        self.assertEqual(self.client.get(url + "&lookup=PIL-LOCAL").json()["items"][0]["id"], self.variant.pk)
        body = dict(from_store=self.branch.pk, from_warehouse=self.warehouse.pk,
                    to_store=self.sibling.pk, to_warehouse=self.sibling_warehouse.pk,
                    variant=self.variant.pk, quantity=quantity, workspace_revision=self.client.session[KEY]["revision"],
                    request_key=str(response.context["request_key"]))
        self.assertEqual(self.client.post(url, body).status_code, 302)
        self.assertContains(self.client.post(url, body), "already submitted")
        self.transfer = StockTransfer.objects.get()
        self.detail = reverse("inventory:transfer_detail", args=[self.transfer.pk])
        self.assertEqual(self.transfer.status, "pending")
        self.assertContains(self.client.get(self.home), "Open transfers")
        self.assertEqual(self.step("approve").status_code, 403)
        self.client.post(self.switch, {"branch": self.branch.pk})
        self.grant_tool("approve")
        self.assertEqual(self.step("approve").status_code, 403)
        self.login_branch(self.owner, self.branch)
        self.assertContains(self.client.get(self.detail), "Approve request")
        if not approve:
            return
        self.assertEqual(self.step("approve").status_code, 302)
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 3)

    def login_branch(self, user, branch):
        self.client.force_login(user)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": branch.pk})

    def step(self, action, **kwargs):
        data = {"workspace_revision": self.client.session[KEY]["revision"], "action": action,
                "version": self.transfer.events.latest("pk").pk}
        return self.client.post(self.detail, {**data, **kwargs})

    def test_replenishment_dispatch_partial_receipt_and_replay(self):
        from apps.inventory.models import StockMovement, StockReservation
        self.request_stock()
        feed = reverse("core:notifications")
        query = {"actions": 1, "revision": self.client.session[KEY]["revision"]}
        self.assertContains(self.client.get(feed, query), "Dispatch transfer")
        self.assertEqual(self.client.get(feed, dict(query, revision="wrong")).status_code, 403)
        hold = StockReservation.objects.create(warehouse=self.warehouse, variant=self.variant, quantity=2,
                                               reference_type="hold", reference_id="1")
        self.assertEqual(self.step("dispatch").status_code, 302)
        self.transfer.refresh_from_db()
        self.assertEqual(self.transfer.status, "approved")
        self.assertFalse(StockMovement.objects.exists())
        hold.delete()
        self.assertEqual(self.step("dispatch").status_code, 302)
        self.assertEqual(self.step("dispatch").status_code, 403)
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 1)
        self.assertEqual(StockLevel.objects.get(warehouse=self.sibling_warehouse, variant=self.variant).quantity, 91)
        self.login_branch(self.staff, self.sibling)
        self.assertEqual(self.step("receive").status_code, 403)
        self.grant_tool("receive")
        self.assertContains(self.client.get(self.detail), "Record receipt")
        key = f"qty_{self.transfer.items.get().pk}"
        version = self.transfer.events.latest("pk").pk
        for invalid in ["3", "0.5", "-1", "NaN"]:
            self.step("receive", **{key: invalid})
        self.assertEqual(self.transfer.items.get().received, 0)
        self.step("receive", **{key: "1"})
        self.step("receive", version=version, **{key: "1"})
        self.assertEqual(self.transfer.items.get().remaining, 1)
        self.step("report", note="One missing")
        self.assertContains(self.client.get(self.detail), "Shortage reported")
        self.step("receive", **{key: "1"})
        self.transfer.refresh_from_db()
        self.assertEqual(self.transfer.status, "completed")
        self.assertEqual(StockLevel.objects.get(warehouse=self.sibling_warehouse, variant=self.variant).quantity, 93)
        self.assertEqual(StockMovement.objects.count(), 3)
        self.assertEqual(self.transfer.events.filter(action="receive", actor=self.staff).count(), 2)

    def test_replenishment_rejection_requires_reason_and_never_moves_stock(self):
        from apps.inventory.models import StockMovement
        self.request_stock(approve=False)
        self.step("reject", note=" ")
        self.transfer.refresh_from_db()
        self.assertEqual(self.transfer.status, "pending")
        self.step("reject", note="Insufficient supply")
        self.transfer.refresh_from_db()
        self.assertEqual(self.transfer.status, "rejected")
        self.assertEqual(self.step("dispatch").status_code, 403)
        self.assertFalse(StockMovement.objects.exists())

    def test_replenishment_preserves_lots_and_rolls_back_invalid_receipt(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.inventory.models import Batch
        self.request_stock()
        for days in (-1, 5):
            lot = Batch.objects.create(variant=self.variant, batch_number=f"LOT-{days}",
                                       expiry_date=timezone.localdate() + timedelta(days=days))
            StockLevel.objects.create(warehouse=self.warehouse, variant=self.variant, batch=lot, quantity=1)
        self.step("dispatch")
        first, second = self.transfer.items.order_by("pk")
        self.assertEqual(first.batch, lot)
        self.assertIsNone(second.batch)
        self.login_branch(self.staff, self.sibling)
        self.grant_tool("receive")
        self.step("receive", **{f"qty_{first.pk}": "1", f"qty_{second.pk}": "2"})
        self.assertFalse(StockLevel.objects.filter(batch=lot, warehouse=self.sibling_warehouse).exists())
        self.step("receive", **{f"qty_{first.pk}": "1", f"qty_{second.pk}": "1"})
        self.assertEqual(StockLevel.objects.get(batch=lot, warehouse=self.sibling_warehouse).quantity, 1)
        self.assertEqual(StockLevel.objects.get(warehouse=self.sibling_warehouse, variant=self.variant,
                                               batch=None).quantity, 92)

    def test_replenishment_confirmed_shortage(self):
        self.request_stock()
        self.step("dispatch")
        self.login_branch(self.staff, self.sibling)
        self.grant_tool("receive")
        self.step("report", note="Missing shipment")
        self.login_branch(self.owner, self.branch)
        self.step("confirm", note="Confirmed lost by carrier")
        self.transfer.refresh_from_db()
        self.assertEqual(self.transfer.status, "short_closed")
        self.assertEqual(StockLevel.objects.get(warehouse=self.sibling_warehouse, variant=self.variant).quantity, 91)
        self.assertEqual(self.step("confirm").status_code, 403)

    def test_transfer_requires_source_workspace_and_independent_create_grant(self):
        self.grant_tool("inventory:transfer_list")
        url = reverse("inventory:transfer_create")
        data = {"from_store": self.branch.pk, "from_warehouse": self.warehouse.pk,
                "to_store": self.sibling.pk, "to_warehouse": self.sibling_warehouse.pk,
                "variant": self.variant.pk, "quantity": "1", "workspace_revision": self.client.session[KEY]["revision"]}
        self.assertEqual(self.client.post(url, data).status_code, 403)
        create = self.grant_tool("inventory:transfer_create")
        response = self.client.get(url)
        self.assertContains(response, "data-product-search")
        self.assertNotContains(response, self.variant.sku)
        self.assertEqual(self.client.get(url, {"lookup": self.variant.sku}).json()["items"][0]["id"], self.variant.pk)
        self.assertEqual(self.client.get(url, {"lookup": "PIL-FOREIGN"}).json()["items"], [])
        self.assertContains(self.client.get(reverse("inventory:transfer_list")), url)
        self.assertEqual(self.client.post(url, dict(data, from_store=self.sibling.pk)).status_code, 403)
        self.assertEqual(self.client.post(url, dict(data, workspace_revision="stale")).status_code, 403)
        self.assertEqual(self.client.post(url, dict(data, quantity="NaN")).status_code, 200)
        self.assertFalse(StockTransfer.objects.exists())
        response = self.client.post(url, data)
        transfer = StockTransfer.objects.get()
        self.assertRedirects(response, reverse("inventory:transfer_detail", args=[transfer.pk]))
        create.delete()
        self.assertEqual(self.client.post(url, data).status_code, 403)
        levels = StockLevel.objects.filter(variant=self.variant)
        self.assertEqual(levels.get(warehouse=self.warehouse).quantity, 2)
        self.assertEqual(levels.get(warehouse=self.sibling_warehouse).quantity, 92)

    def test_count_entry_and_application_are_independent(self):
        self.grant_tool("inventory:count_list")
        revision = self.client.session[KEY]["revision"]
        create = reverse("inventory:count_create")
        data = {"store": self.branch.pk, "warehouse": self.warehouse.pk, "workspace_revision": revision}
        self.assertEqual(self.client.post(create, data).status_code, 403)
        self.grant_tool("inventory:count_create")
        self.assertEqual(self.client.post(create, dict(data, warehouse=self.sibling_warehouse.pk)).status_code, 200)
        response = self.client.post(create, data)
        count = StockCount.objects.get()
        url = reverse("inventory:count_detail", args=[count.pk])
        self.assertRedirects(response, url)
        line = count.items.get()
        values = {"workspace_revision": revision, "version": 0, f"counted_{line.pk}": "6"}
        self.assertNotContains(self.client.get(url), "Save counts")
        self.assertEqual(self.client.post(url, dict(values, action="save")).status_code, 403)
        self.grant_tool("update")
        self.assertContains(self.client.get(url), "Save counts")
        self.assertEqual(self.client.post(url, dict(values, action="save")).status_code, 302)
        line.refresh_from_db()
        self.assertEqual(line.counted_quantity, 6)
        self.assertEqual(self.client.post(url, dict(values, action="apply")).status_code, 403)
        self.assertEqual(self.client.post(url, dict(values, action="cancel")).status_code, 403)
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 3)
        self.grant_tool("apply")
        self.assertEqual(self.client.post(url, dict(values, action=["save", "apply"])).status_code, 403)
        self.assertEqual(self.client.post(url, dict(values, action="apply")).status_code, 403)
        self.assertTrue(count.blind)
        from apps.inventory import services
        with self.assertRaises(services.StockError):
            services.apply_count(count, self.staff)
        self.assertNotContains(self.client.get(url), "System quantity")
        self.assertNotContains(self.client.get(url, {"sheet": "1"}), "System quantity")
        self.assertEqual(self.client.post(url, dict(values, action="submit", version=1)).status_code, 302)
        count.refresh_from_db()
        self.assertEqual(count.status, "pending")
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 3)
        decision = dict(action="approve", version=2, workspace_revision=revision)
        self.assertEqual(self.client.post(url, decision).status_code, 403)
        self.login_branch(self.owner, self.branch)
        decision["workspace_revision"] = self.client.session[KEY]["revision"]
        self.assertContains(self.client.get(url), "Over +3")
        self.assertEqual(self.client.post(url, {**decision, f"counted_{line.pk}": 100}).status_code, 403)
        self.assertEqual(self.client.post(url, decision).status_code, 302)
        self.assertEqual(self.client.post(url, decision).status_code, 302)
        count.refresh_from_db()
        self.assertEqual(count.reviewed_by, self.owner)
        self.assertEqual(count.status, "applied")
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 6)

    @override_settings(DATA_UPLOAD_MAX_NUMBER_FIELDS=1000)
    def test_count_large_sheet_uses_one_field_and_handles_missing_script(self):
        import json
        from urllib.parse import urlencode
        from apps.inventory.models import StockCountItem
        self.grant_tool("inventory:count_list")
        self.grant_tool("update")
        count = StockCount.objects.create(warehouse=self.warehouse, number="CNT-LARGE", requires_review=True)
        StockCountItem.objects.bulk_create([
            StockCountItem(count=count, variant=self.variant, expected_quantity=1)
            for _ in range(1002)
        ])
        url = reverse("inventory:count_detail", args=[count.pk])
        page = self.client.get(url)
        self.assertContains(page, 'data-count-key="counted_', count=1002)
        self.assertNotContains(page, 'name="counted_')
        self.assertContains(page, "count-entries.js")
        ids = list(count.items.order_by("pk").values_list("pk", flat=True))
        entries = {f"counted_{pk}": "" for pk in ids}
        entries[f"counted_{ids[0]}"] = "0"
        entries[f"counted_{ids[-1]}"] = "7"
        data = dict(workspace_revision=self.client.session[KEY]["revision"], action="save",
                    version=0, entries=json.dumps(entries))
        response = self.client.post(url, urlencode(data), content_type="application/x-www-form-urlencoded")
        self.assertEqual(response.status_code, 302)
        self.assertContains(self.client.post(url, dict(data, version=1, entries="")), "No quantities were sent")
        self.assertEqual(count.items.get(pk=ids[0]).counted_quantity, 0)
        self.assertEqual(count.items.get(pk=ids[-1]).counted_quantity, 7)
        self.assertEqual(count.items.filter(counted_quantity__isnull=True).count(), 1000)

    def test_count_barcode_compact_entries_and_recount_after_sale(self):
        import json
        from apps.catalog.models import ProductBarcode
        from apps.inventory.models import StockMovement
        from apps.inventory.services import post_movement
        for code in ("inventory:count_list", "inventory:count_create", "update"):
            self.grant_tool(code)
        ProductBarcode.objects.create(variant=self.variant, code="99881122")
        revision = self.client.session[KEY]["revision"]
        response = self.client.post(reverse("inventory:count_create"), {
            "warehouse": self.warehouse.pk, "store": self.branch.pk,
            "workspace_revision": revision, "counting_mode": "visible"})
        count = StockCount.objects.get()
        line = count.items.get()
        url = response.url
        page = self.client.get(url)
        self.assertContains(page, "System quantity")
        self.assertContains(page, "99881122")
        self.assertContains(self.client.get(url, {"sheet": "1"}), self.variant.sku)
        data = dict(action="submit", version=0, workspace_revision=revision)
        def submit(qty):
            return self.client.post(url, dict(data, entries=json.dumps({f"counted_{line.pk}": qty})))
        self.assertContains(submit(""), "Complete every line")
        self.assertContains(submit("2.5"), "whole number")
        self.assertEqual(submit("0").status_code, 302)
        self.login_branch(self.owner, self.branch)
        review = dict(action="approve", version=1, workspace_revision=self.client.session[KEY]["revision"])
        post_movement(warehouse=self.warehouse, variant=self.variant, quantity=-1,
                      movement_type=StockMovement.Type.POS_SALE)
        self.assertContains(self.client.get(url), "Stock moved")
        self.assertEqual(self.client.post(url, review).status_code, 302)
        self.assertEqual(self.client.post(url, dict(review, action="return")).status_code, 302)
        count.refresh_from_db()
        self.assertEqual(count.status, "pending")
        self.assertFalse(StockMovement.objects.filter(reference_type="count").exists())
        self.assertEqual(self.client.post(url, dict(review, action="return", remarks="Recheck aisle")).status_code, 302)
        line.refresh_from_db()
        count.refresh_from_db()
        self.assertEqual(count.status, "open")
        self.assertIsNone(line.counted_quantity)
        self.assertEqual(line.expected_quantity, 2)
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 2)
        self.assertContains(self.client.get(url), "Recheck aisle")

    def test_count_reviewer_requires_update_and_apply_and_cannot_have_entered_quantities(self):
        from apps.inventory.models import StockCountItem
        self.grant_tool("inventory:count_list")
        self.grant_tool("apply")
        count = StockCount.objects.create(warehouse=self.warehouse, number="CNT-REVIEW",
                                          status="pending", submitted_by=self.owner, requires_review=True)
        StockCountItem.objects.create(count=count, variant=self.variant, expected_quantity=3, counted_quantity=2)
        url = reverse("inventory:count_detail", args=[count.pk])
        data = dict(action="approve", version=0, workspace_revision=self.client.session[KEY]["revision"])
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.grant_tool("update")
        self.assertContains(self.client.get(url), "Approve and post")
        count.counters.add(self.staff)
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertNotContains(self.client.get(url), "Approve and post")
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 3)

    def test_cancel_is_branch_scoped_and_cannot_change_quantities(self):
        self.grant_tool("inventory:count_list")
        self.grant_tool("cancel")
        data = {"action": "cancel", "version": 0, "workspace_revision": self.client.session[KEY]["revision"]}
        other = StockCount.objects.create(warehouse=self.sibling_warehouse, number="CNT-OTHER")
        local = StockCount.objects.create(warehouse=self.warehouse, number="CNT-LOCAL")
        self.assertEqual(self.client.post(reverse("inventory:count_detail", args=[other.pk]), data).status_code, 404)
        url = reverse("inventory:count_detail", args=[local.pk])
        response = self.client.get(url)
        self.assertContains(response, "Cancel count")
        self.assertNotContains(response, "Save counts")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        local.refresh_from_db()
        self.assertEqual(local.status, "cancelled")
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 3)


    def grant_report(self, resource, code):
        action, _ = CapabilityAction.objects.get_or_create(code=code, defaults={"name": code})
        cap, _ = ResourceCapability.objects.update_or_create(
            resource=ModuleResource.objects.get(module=self.module, code=resource),
            action=action, defaults={"is_active": True})
        return JobPositionCapability.objects.create(position=self.position, capability=cap)

    def test_reporting_is_filtered_and_cost_requires_its_own_grant(self):
        self.assertEqual(self.client.get(self.url, {"format": "csv"}).status_code, 403)
        self.grant_report("stock", "export")
        response = self.client.get(self.url, {"format": "csv"})
        level = StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant)
        level.packed = 1
        level.save()
        self.assertContains(self.client.get(self.url), "In packages")
        self.assertContains(self.client.get(self.url, {"format": "csv"}), "Unpacked,In packages")
        self.assertContains(response, "PIL-LOCAL")
        self.assertNotContains(response, "PIL-FOREIGN")
        self.assertNotContains(response, "Value (cost)")
        self.assertNotContains(self.client.get(self.url, {"format": "csv", "q": "absent"}), "PIL-LOCAL")
        grant = self.grant_report("stock", "view_cost")
        self.assertContains(self.client.get(self.url), "15.00")
        self.assertContains(self.client.get(self.url, {"format": "csv"}), "Value (cost)")
        grant.delete()
        self.assertNotContains(self.client.get(self.url), "Value (cost)")
        self.assertEqual(self.client.get(self.url, {"format": "xlsx", "warehouse": self.sibling_warehouse.pk}).status_code, 403)

    def test_balance_history_and_exports_respect_independent_grants(self):
        from apps.inventory.models import StockMovement
        params = {"detail": self.variant.pk}
        response = self.client.get(self.url, params)
        self.assertNotContains(response, "Ledger check")
        self.assertEqual(len(response.context["rows"]), 1)
        foreign = StockLevel.objects.exclude(variant=self.variant).get(warehouse=self.warehouse)
        self.assertEqual(self.client.get(self.url, {"detail": foreign.variant_id}).status_code, 403)
        route = "inventory:movement_list"
        self.grant_tool(route)
        self.assertContains(self.client.get(self.url, params), "No history")
        for wh, qty in ((self.warehouse, 3), (self.sibling_warehouse, 91)):
            StockMovement.objects.create(warehouse=wh, variant=self.variant, movement_type="opening",
                                         quantity=qty, balance_after=qty, reference_label=wh.code)
        self.assertContains(self.client.get(self.url, params), "Matched")
        StockMovement.objects.filter(warehouse=self.warehouse).update(balance_after=7)
        self.assertEqual(self.client.get(self.url, params).context["rows"][0]["status"], "Review")
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 3)
        url = reverse(route)
        self.assertEqual(self.client.get(url, {"format": "csv"}).status_code, 403)
        self.grant_report("movements", "export")
        self.assertNotContains(self.client.get(url, {"format": "csv"}), self.sibling_warehouse.code)
        self.assertTrue(self.client.get(url, {"format": "xlsx"}).content.startswith(b"PK"))

    def test_location_codes_are_branch_local(self):
        from apps.stores.forms import WarehouseForm
        data = {"name": "Overflow", "code": " ovf ", "kind": "warehouse", "is_active": True}
        for store in (self.branch, self.sibling):
            form = WarehouseForm({**data, "store": store.pk})
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.save().code, "OVF")
        duplicate = WarehouseForm({**data, "name": "Another", "code": "OVF", "store": self.branch.pk})
        self.assertIn("code", duplicate.errors)

    def test_count_filter_and_expiry_search(self):
        from datetime import date, timedelta
        from apps.inventory.models import Batch
        self.grant_tool("inventory:count_list")
        self.grant_tool("inventory:expiry")
        StockCount.objects.create(warehouse=self.warehouse, number="CNT-A", note="aisle")
        StockCount.objects.create(warehouse=self.warehouse, number="CNT-B", note="aisle", status="cancelled")
        response = self.client.get(reverse("inventory:count_list"), {"q": "aisle", "status": "open"})
        self.assertContains(response, "CNT-A")
        self.assertNotContains(response, "CNT-B")
        batch = Batch.objects.create(variant=self.variant, batch_number="FIND-LOT",
                                     expiry_date=date.today() + timedelta(days=3))
        StockLevel.objects.create(variant=self.variant, warehouse=self.warehouse, batch=batch, quantity=1)
        url = reverse("inventory:expiry")
        self.assertContains(self.client.get(url, {"q": "FIND"}), "FIND-LOT")
        self.assertNotContains(self.client.get(url, {"q": "absent"}), "FIND-LOT")

    def test_count_choices_reject_foreign_category_even_on_inconsistent_local_product(self):
        from apps.catalog.models import Category, Product
        self.grant_tool("inventory:count_list")
        self.grant_tool("inventory:count_create")
        category = Category.objects.create(business_entity=self.other, name="Foreign department", code="OTH")
        Product.objects.filter(pk=self.variant.product_id).update(category=category)
        url = reverse("inventory:count_create")
        self.assertNotContains(self.client.get(url), category.name)
        response = self.client.post(url, {
            "workspace_revision": self.client.session[KEY]["revision"],
            "store": self.branch.pk, "warehouse": self.warehouse.pk, "category": category.pk,
        })
        self.assertIn("category", response.context["form"].errors)
        self.assertFalse(StockCount.objects.exists())

    def test_workspace_stock_services_require_selected_origin_even_with_two_assignments(self):
        from types import SimpleNamespace
        from apps.inventory import services
        from apps.stores.business_workspace_session import current_workspace
        request = SimpleNamespace(inventory_overview_workspace=current_workspace(self.staff, self.client.session))
        self.assertEqual(request.inventory_overview_workspace.branch_id, self.branch.pk)
        with self.assertRaises(services.StockError):
            services.create_count(warehouse=self.sibling_warehouse, user=self.staff, request=request)
        with self.assertRaises(services.StockError):
            services.transfer_stock(from_warehouse=self.sibling_warehouse, to_warehouse=self.warehouse,
                                    lines=[(self.variant, 1)], user=self.staff, request=request)
        self.assertFalse(StockTransfer.objects.exists())
        self.assertFalse(StockCount.objects.exists())

    def test_overview_excludes_product_linked_to_another_business_unit(self):
        from apps.catalog.models import Product, UnitOfMeasurement
        unit = UnitOfMeasurement.objects.create(business_entity=self.other, name="Foreign unit", abbreviation="fux")
        Product.objects.filter(pk=self.variant.product_id).update(base_unit=unit)
        response = self.client.get(reverse("inventory:overview"))
        self.assertNotContains(response, self.variant.product.name)
        self.assertNotContains(response, unit.abbreviation)


class ReorderSuggestionTests(SimpleTestCase):
    def test_increment_and_no_demand(self):
        from decimal import Decimal as D
        from apps.inventory.monitor import suggestion

        self.assertEqual(suggestion(D(0), D(0), D(0), D(0), True), 0)
        self.assertEqual(suggestion(D(0), D("2.5"), D(0), D(0), False), 3)
        self.assertEqual(suggestion(D("0.1"), D(0), D(0), D(1), True), D("0.367"))
        self.assertEqual(suggestion(D("2"), D(3), D(12), D(0), False), 10)
