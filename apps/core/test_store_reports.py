from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.inventory.models import Batch, StockLevel, StockMovement
from apps.stores.models import Warehouse

from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.sales.models import Payment, Sale, SaleReturn
from . import test_inventory_overview_pilot as fixtures
from .action_registry import INVENTORY_ACTIONS, REPORTS, REPORT_ACTIONS
from .page_registry import BY_KEY
from .entitlements import deployment_catalog, required_modules
from .models import CapabilityAction, ModuleResource, PageRoute, RegisteredPage, ResourceCapability
from .page_action_registry import page_for_action
from .store_reports import PAGES, INVENTORY_SLUGS


@override_settings(ERP_STORE_INVENTORY_ENABLED=True, ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=True,
                   ERP_STORE_REPORTS_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True,
                   OTP_LOGIN_INTEGRATION_ENABLED=False)
class StoreReportsTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules(REPORTS, deployment_catalog()))
        self.pages, self.caps = {}, {}
        sources = [BY_KEY[k] for k in ("inventory.overview", "inventory.expiry", "inventory.movements")]
        for definition in [*PAGES.values(), *sources]:
            key = definition.key
            page, _ = RegisteredPage.objects.update_or_create(
                key=key, defaults={"module_id": definition.module, "label": definition.label, "is_active": True})
            for name in definition.routes:
                PageRoute.objects.update_or_create(route_name=name, slug=definition.slug or "", defaults={"page": page})
            self.pages[key] = page
        inventory = [c for c in INVENTORY_ACTIONS if c.resource in {"stock", "expiry", "movements"}
                     and c.action in {"view", "export", "view_cost"}]
        for contract in (*REPORT_ACTIONS, *inventory):
            resource, _ = ModuleResource.objects.get_or_create(
                module_id=contract.module, code=contract.resource, defaults={"name": contract.resource})
            action, _ = CapabilityAction.objects.get_or_create(
                code=contract.action, defaults={"name": contract.action})
            cap, _ = ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
            self.caps[contract.resource, contract.action] = (cap, page_for_action(contract.key))
        self.enter(self.staff)
        self.sale = Sale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.staff,
                                        subtotal=25, total=25, number="OWN-001")

    def enter(self, user):
        self.client.force_login(user)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})

    def allow(self, resource, action="view"):
        cap, key = self.caps[resource, action]
        JobPositionPageAccess.objects.update_or_create(
            position=self.position, page=self.pages[key], defaults={"is_allowed": True})
        return JobPositionCapability.objects.create(position=self.position, capability=cap)

    def test_staff_report_grant_and_export_are_independent(self):
        index = reverse("reports:index")
        url = reverse("reports:report", args=["sales-summary"])
        self.assertEqual(self.client.get(index).status_code, 403)
        self.assertEqual(self.client.get(url).status_code, 403)
        view = self.allow("sales_summary")
        self.assertContains(self.client.get(reverse("stores:store_management")), index)
        self.assertContains(self.client.get(index), url)
        self.assertNotContains(self.client.get(index), "Sales by cashier")
        self.assertEqual(self.client.get(reverse("reports:report", args=["sales-by-cashier"])).status_code, 403)
        response = self.client.get(url)
        self.assertNotContains(response, "export=csv")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.client.get(url, {"export": "csv"}).status_code, 403)
        self.allow("sales_summary", "export")
        self.assertContains(self.client.get(url), "export=csv")
        self.assertEqual(self.client.get(url, {"export": "xlsx"}).content[:2], b"PK")
        view.delete()
        self.assertEqual(self.client.get(url, {"export": "csv"}).status_code, 403)

    def test_owner_branch_totals_and_filters(self):
        self.enter(self.owner)
        other = Sale.objects.create(store=self.sibling, warehouse=self.sibling_warehouse,
                                    cashier=self.staff, number="SIB-002", subtotal=900, total=900)
        Payment.objects.create(sale=other, amount=900, method="maya")
        Payment.objects.create(sale=self.sale, amount=25, method="cash")
        SaleReturn.objects.create(sale=self.sale, number="R-01", created_by=self.staff,
                                  reason="Test", refund_amount=5)
        for slug in PAGES:
            with self.subTest(slug=slug):
                self.assertEqual(self.client.get(reverse("reports:report", args=[slug])).status_code, 200)
        url = reverse("reports:report", args=["sales-summary"])
        data = self.client.get(url, {"period": "monthly"}).context["data"]
        self.assertEqual(data.rows[0][-3:], [25, 5, 20])
        payments = reverse("reports:report", args=["sales-by-payment"])
        csv = self.client.get(payments, {"export": "csv"})
        self.assertContains(csv, "Cash")
        self.assertNotContains(csv, "900")
        for query in ({"store": self.sibling.pk}, {"period": "bad"}, {"export": "pdf"},
                      {"from": "invalid"}, {"export": ["csv", "xlsx"]}):
            self.assertEqual(self.client.get(url, query).status_code, 403)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(self.client.get(reverse("reports:report", args=["profit-and-loss"])).status_code, 403)
        self.plan.modules.remove(REPORTS)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_location_filter_and_cost_require_both_permission_layers(self):
        stock = reverse("reports:report", args=["stock-current"])
        value = reverse("reports:report", args=["inventory-valuation"])
        self.allow("stock_current")
        other_location = Warehouse.objects.create(store=self.branch, name="Storage", code="STORAGE")
        StockLevel.objects.create(warehouse=other_location, variant=self.variant, quantity=8)
        response = self.client.get(stock)
        self.assertContains(response, "PIL-LOCAL")
        self.assertNotContains(response, "PIL-FOREIGN")
        self.assertNotContains(response, "Pilot sibling warehouse")
        self.assertEqual(response.context["data"].rows[0][3], 11)
        self.assertEqual(self.client.get(stock, {"location": other_location.pk}).context["data"].rows[0][3], 8)
        self.assertEqual(self.client.get(stock, {"location": self.sibling_warehouse.pk}).status_code, 403)
        self.allow("inventory_valuation")
        self.allow("inventory_valuation", "export")
        self.assertEqual(self.client.get(value).status_code, 403)
        self.assertNotContains(self.client.get(reverse("reports:index")), value)
        cost = self.allow("stock", "view_cost")
        self.assertEqual(self.client.get(value).context["data"].rows[0][-1], 55)
        self.assertEqual(self.client.get(value, {"export": "csv"}).status_code, 403)
        self.allow("stock", "export")
        download = self.client.get(value, {"export": "csv", "location": self.warehouse.pk})
        self.assertContains(download, "15.00")
        cost.delete()
        self.assertEqual(self.client.get(value, {"export": "xlsx"}).status_code, 403)
        self.page_grant.delete()
        self.assertEqual(self.client.get(stock).status_code, 403)

    def test_expiry_window_and_writeoffs_follow_branch(self):
        today = timezone.localdate()
        for label, days, location in (("Expired", -1, self.warehouse), ("Soon", 30, self.warehouse),
                                      ("Later", 31, self.warehouse), ("Sibling", 1, self.sibling_warehouse)):
            batch = Batch.objects.create(variant=self.variant, batch_number=label,
                                         expiry_date=today + timedelta(days=days))
            StockLevel.objects.create(warehouse=location, variant=self.variant, batch=batch, quantity=1)
        url = reverse("reports:report", args=["expiring"])
        self.allow("expiring")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("expiry")
        data = self.client.get(url, {"days": "30"}).context["data"]
        self.assertEqual([row[3] for row in data.rows], ["Expired", "Soon"])
        self.assertEqual(self.client.get(url, {"days": "31"}).status_code, 403)
        for location, kind in ((self.warehouse, "damaged"), (self.warehouse, "opening"),
                               (self.sibling_warehouse, "expired")):
            StockMovement.objects.create(warehouse=location, variant=self.variant, movement_type=kind,
                                         quantity=-1, balance_after=2)
        self.allow("movements")
        self.allow("damaged")
        url = reverse("reports:report", args=["damaged"])
        data = self.client.get(url).context["data"]
        self.assertEqual([row[4] for row in data.rows], ["Damaged goods"])

    def test_stock_thresholds_and_disabled_inventory(self):
        self.enter(self.owner)
        product = self.variant.product
        product.reorder_level = 3
        product.save(update_fields=["reorder_level"])
        low = reverse("reports:report", args=["low-stock"])
        out = reverse("reports:report", args=["out-of-stock"])
        self.assertContains(self.client.get(low), "PIL-LOCAL")
        self.assertNotContains(self.client.get(out), "PIL-LOCAL")
        StockLevel.objects.filter(warehouse=self.warehouse, variant=self.variant).update(quantity=0)
        self.assertNotContains(self.client.get(low), "PIL-LOCAL")
        self.assertContains(self.client.get(out), "PIL-LOCAL")
        with self.settings(ERP_STORE_INVENTORY_ENABLED=False):
            for slug in INVENTORY_SLUGS:
                self.assertEqual(self.client.get(reverse("reports:report", args=[slug])).status_code, 403)
            self.assertEqual(self.client.get(reverse("reports:report", args=["sales-summary"])).status_code, 200)

    def test_setup_and_registry_drift(self):
        output = StringIO()
        call_command("prepare_store_reports", stdout=output)
        self.assertIn("12 pages, 24 actions, 0 changes. No grants assigned.", output.getvalue())
        url = reverse("reports:report", args=["sales-summary"])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("sales_summary")
        PageRoute.objects.filter(page=self.pages["reports.sales-summary"]).delete()
        self.assertEqual(self.client.get(url).status_code, 403)
