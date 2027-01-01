from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.inventory.models import Batch, StockLevel, StockMovement
from apps.stores.models import Warehouse
from apps.purchases.models import GoodsReceipt, PurchaseOrder, PurchasePayment, PurchaseReturn
from apps.suppliers.models import Supplier

from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.expenses.models import Expense, ExpenseCategory
from apps.sales.models import Payment, Sale, SaleItem, SaleItemAllocation, SaleReturn, SaleReturnItem
from .action_registry import EXPENSES, EXPENSE_ACTIONS, SALES, SALES_ACTIONS
from . import test_inventory_overview_pilot as fixtures
from .action_registry import INVENTORY_ACTIONS, PURCHASES, PURCHASING_ACTIONS, REPORTS, REPORT_ACTIONS
from .page_registry import BY_KEY
from .entitlements import deployment_catalog, required_modules
from .models import CapabilityAction, ModuleResource, PageRoute, RegisteredPage, ResourceCapability
from .page_action_registry import page_for_action
from .store_reports import PAGES, INVENTORY_SLUGS


@override_settings(ERP_STORE_EXPENSES_ENABLED=True, ERP_STORE_SALES_READ_ENABLED=True,
                   ERP_STORE_PURCHASING_ENABLED=True, ERP_STORE_INVENTORY_ENABLED=True, ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=True,
                   ERP_STORE_REPORTS_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True,
                   OTP_LOGIN_INTEGRATION_ENABLED=False)
class StoreReportsTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules(REPORTS, deployment_catalog()))
        self.plan.modules.add(*required_modules(PURCHASES, deployment_catalog()))
        for module in (EXPENSES, SALES):
            self.plan.modules.add(*required_modules(module, deployment_catalog()))
        self.pages, self.caps = {}, {}
        sources = [BY_KEY[k] for k in ("inventory.overview", "inventory.adjustments", "inventory.expiry", "inventory.movements",
                                       "purchases.orders", "purchases.receiving", "purchases.payments",
                                       "business.expenses", "sales.transactions", "sales.returns")]
        for definition in [*PAGES.values(), *sources]:
            key = definition.key
            page, _ = RegisteredPage.objects.update_or_create(
                key=key, defaults={"module_id": definition.module, "label": definition.label, "is_active": True})
            for name in definition.routes:
                PageRoute.objects.update_or_create(route_name=name, slug=definition.slug or "", defaults={"page": page})
            self.pages[key] = page
        inventory = [c for c in INVENTORY_ACTIONS if c.resource in {"stock", "expiry", "movements"}
                     and c.action in {"view", "export", "view_cost", "adjust"}]
        purchasing = [c for c in PURCHASING_ACTIONS if c.action == "view" and c.resource in {"orders", "receipts", "payments"}]
        expenses = [c for c in EXPENSE_ACTIONS if c.resource == "records" and c.action == "view"]
        sales = [c for c in SALES_ACTIONS if c.resource in {"transactions", "returns"}
                 and c.action in {"view", "view_branch"}]
        for contract in (*REPORT_ACTIONS, *inventory, *purchasing, *expenses, *sales):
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

    def test_kitchen_performance_and_delays(self):
        from apps.sales.models import KitchenTicket
        from unittest.mock import patch

        url = reverse("reports:report", args=["sales-summary"])
        paid = timezone.localtime().replace(hour=9, minute=0, second=0, microsecond=0) - timedelta(days=2)
        params = {"period": "kitchen", "from": paid.date(), "to": paid.date()}
        self.assertEqual(self.client.get(url, params).status_code, 403)
        self.allow("sales_summary")
        self.assertContains(self.client.get(reverse("reports:index")), url + "?period=kitchen")

        def ticket(number, *, sibling=False, claimed=None):
            sale = Sale.objects.create(store=self.sibling if sibling else self.branch,
                                       warehouse=self.sibling_warehouse if sibling else self.warehouse,
                                       cashier=self.staff, number=number, subtotal=10, total=10)
            Sale.objects.filter(pk=sale.pk).update(created_at=paid)
            return KitchenTicket.objects.create(sale=sale, claimed_at=claimed)

        def line(order, minutes=None, returned=0):
            SaleItem.objects.create(sale=order.sale, variant=self.variant, quantity=1, unit_price=10,
                                    gross_amount=10, net_amount=10, tax_amount=0, line_total=10,
                                    returned_quantity=returned, needs_preparation=True,
                                    prepared_at=paid + timedelta(minutes=minutes) if minutes else None)

        first = ticket("K-1", claimed=paid + timedelta(minutes=25))
        line(first, 4)
        line(first, 17)
        line(ticket("K-2"), 15)
        pending = ticket("K-3")
        line(pending, 2)
        line(pending)
        line(ticket("K-4"), returned=1)
        line(ticket("K-5", sibling=True))
        with patch("apps.reports.kitchen.now", return_value=paid + timedelta(minutes=30)):
            response = self.client.get(url, params)
            self.assertContains(response, "View delayed orders")
            data = response.context["data"]
            self.assertEqual(data.rows, [["09:00", 3, 1, 2, 1, 2, 16, 25]])
            self.assertEqual(dict(data.summary)["Peak hours"], "09:00")
            details = dict(params, period="delays")
            rows = self.client.get(url, details).context["data"].rows
            self.assertEqual([row[0] for row in rows], [pending.number, first.number])
            self.assertEqual(self.client.get(url, dict(details, target="30")).context["data"].rows, [])
        self.assertEqual(self.client.get(url, dict(params, target="invalid")).status_code, 403)
        self.assertEqual(self.client.get(url, dict(params, export="csv")).status_code, 403)
        self.allow("sales_summary", "export")
        self.assertContains(self.client.get(url, dict(details, export="csv")), pending.number)

    def test_owner_dashboard_compares_branches_and_periods(self):
        from apps.core.utils import day_start
        from apps.stores.business_workspace_session import KEY
        today = timezone.localdate()
        url = reverse("reports:report", args=["profit-and-loss"])
        params = {"dashboard": "1", "from": today.isoformat(), "to": today.isoformat()}
        self.enter(self.owner)
        original = self.client.session[KEY]
        self.spending()
        for branch, warehouse, amount, previous in (
                (self.branch, self.warehouse, 100, False),
                (self.sibling, self.sibling_warehouse, 1200, False),
                (self.branch, self.warehouse, 50, True)):
            sale = Sale.objects.create(store=branch, warehouse=warehouse, cashier=self.owner,
                                       number=f"S-{amount}", subtotal=amount, total=amount)
            if previous:
                Sale.objects.filter(pk=sale.pk).update(created_at=day_start(today - timedelta(days=1)))
            item = SaleItem.objects.create(sale=sale, variant=self.variant, quantity=1,
                                           unit_price=amount, unit_cost=10, gross_amount=amount,
                                           net_amount=amount, line_total=amount)
            SaleItemAllocation.objects.create(item=item, base_quantity=1)
        result = self.client.get(url, params)
        self.assertContains(result, "Branch performance")
        self.assertContains(result, "Incomplete results")
        self.assertEqual([c["value"] for c in result.context["cards"]], [1300, 1280, 903, 377])
        self.assertEqual(result.context["cards"][3]["previous"], 40)
        self.assertEqual(result.context["cards"][3]["delta"], 337)
        self.assertEqual(result.context["rows"][0]["branch"], self.sibling)
        self.assertEqual(self.client.session[KEY], original)
        focus = self.client.get(url, dict(params, focus=self.branch.pk))
        self.assertEqual(focus.context["cards"][3]["value"], 87)
        self.assertEqual(self.client.get(url, dict(params, focus=9999999)).status_code, 403)
        csv = self.client.get(url, dict(params, export="csv"))
        self.assertContains(csv, self.sibling.code)
        self.assertContains(csv, "Incomplete results")
        self.sibling.currency_symbol = "$"
        self.sibling.save(update_fields=["currency_symbol"])
        split = self.client.get(url, params)
        self.assertTrue(split.context["mixed"])
        self.assertEqual(split.context["cards"][3]["value"], 87)
        self.assertContains(self.client.get(reverse("reports:index")), "Business owner dashboard")
        dashboard = self.client.get(reverse("stores:store_management"))
        self.assertContains(dashboard, "Business owner dashboard")
        self.assertContains(dashboard, "Compare branches and periods")
        self.assertEqual(dict(dashboard.context["owner_metrics"])["Net operating profit"], 87)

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
        self.assertEqual(self.client.get(reverse("reports:report", args=["unknown"])).status_code, 403)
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

    def test_report_search_sort_pages_keep_lot_actions_and_export_all_matches(self):
        self.allow("expiring")
        self.allow("expiry")
        self.allow("stock", "adjust")
        url = reverse("reports:report", args=["expiring"])
        levels = []
        for n in range(13):
            batch = Batch.objects.create(variant=self.variant, batch_number=f"Pack-{n}" if n else "Other",
                                         expiry_date=timezone.localdate() + timedelta(days=n))
            levels.append(StockLevel.objects.create(warehouse=self.warehouse, variant=self.variant,
                                                    batch=batch, quantity=n + 1))
        filters = dict(q="pack-", per_page=10, sort="-7", page=2, location=self.warehouse.pk)
        response = self.client.get(url, filters)
        self.assertEqual(response.context["page_obj"].paginator.count, 12)
        self.assertEqual([row[3] for row in response.context["rows"]], ["Pack-2", "Pack-1"])
        for level in levels[1:3]:
            self.assertContains(response, reverse("inventory:adjust") + "?lot=" + str(level.pk))
        self.assertNotContains(response, reverse("inventory:adjust") + "?lot=" + str(levels[-1].pk))
        self.assertEqual(self.client.get(url, dict(filters, export="csv")).status_code, 403)
        self.enter(self.owner)
        csv = self.client.get(url, dict(filters, export="csv"))
        self.assertEqual(csv.status_code, 200)
        self.assertEqual(csv.content.count(b"Pack-"), 12)
        self.assertNotIn(b"Other", csv.content)
        self.assertLess(csv.content.index(b"Pack-12"), csv.content.index(b"Pack-2"))

    def test_movement_report_reaches_oldest_record_after_five_thousand(self):
        self.enter(self.owner)
        StockMovement.objects.bulk_create([
            StockMovement(warehouse=self.warehouse, variant=self.variant, movement_type="adjustment",
                          quantity=1, balance_after=i + 1, reference_label=f"Test-{i:05d}")
            for i in range(5001)
        ], batch_size=500)
        url = reverse("reports:report", args=["stock-movements"])
        page = self.client.get(url, dict(page=51, per_page=100))
        self.assertContains(page, "Test-00000")
        self.assertEqual(len(page.context["data"].rows), 1)
        oldest = self.client.get(url, dict(sort=1, per_page=10))
        self.assertEqual(len(oldest.context["rows"]), 10)
        self.assertEqual(oldest.context["rows"][0][8], "Test-00000")
        self.assertEqual(page.context["page_obj"].paginator.count, 5001)
        self.assertContains(page, "Last 7 days")
        self.assertContains(self.client.get(url, dict(q="Test-00000", export="csv")), "Test-00000")

    def test_expiry_window_and_writeoffs_follow_branch(self):
        today = timezone.localdate()
        for label, days, location in (("Expired", -1, self.warehouse), ("Soon", 30, self.warehouse),
                                      ("Later", 31, self.warehouse), ("Sibling", 1, self.sibling_warehouse)):
            batch = Batch.objects.create(variant=self.variant, batch_number=label,
                                         expiry_date=today + timedelta(days=days))
            StockLevel.objects.create(warehouse=location, variant=self.variant, batch=batch, quantity=1, quarantined=int(days == 30))
        url = reverse("reports:report", args=["expiring"])
        self.allow("expiring")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("expiry")
        data = self.client.get(url, {"days": "30"}).context["data"]
        self.assertEqual([row[3] for row in data.rows], ["Expired", "Soon"])
        self.assertNotContains(self.client.get(url), "?lot=")
        self.allow("stock", "adjust")
        response = self.client.get(url, {"days": "30"})
        self.assertContains(response, "Write off expired batch")
        self.assertContains(response, "Pull out batch")
        self.assertContains(response, "Manage quarantine")
        self.assertEqual([row[8] for row in data.rows], [0, 1])
        for level_id in data.level_ids:
            self.assertContains(response, reverse("inventory:adjust") + "?lot=" + str(level_id))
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

    def test_purchase_history_requires_source_and_respects_filters(self):
        vendor = Supplier.objects.create(business_entity=self.business, name="Local vendor")
        foreign = Supplier.objects.create(business_entity=self.other, name="Foreign vendor")
        for number, supplier, location, status in (
            ("BR-1", vendor, self.warehouse, "received"), ("BR-2", vendor, self.warehouse, "cancelled"),
            ("SIB-9", vendor, self.sibling_warehouse, "received"), ("BAD-1", foreign, self.warehouse, "received"),
        ):
            PurchaseOrder.objects.create(number=number, supplier=supplier, warehouse=location,
                                         status=status, total=80, order_date=timezone.localdate())
        url = reverse("reports:report", args=["purchase-history"])
        self.allow("purchase_history")
        self.assertEqual(self.client.get(url).status_code, 403)
        orders = self.allow("orders")
        response = self.client.get(url)
        self.assertEqual(response.context["data"].summary, [("Orders", 2), ("Ordered value", 80)])
        self.assertNotContains(response, "Foreign vendor")
        self.assertNotContains(response, "SIB-9")
        for params in ({"location": self.sibling_warehouse.pk}, {"supplier": foreign.pk}, {"status": "bad"}):
            self.assertEqual(self.client.get(url, params).status_code, 403)
        self.assertEqual(self.client.get(url, {"export": "csv"}).status_code, 403)
        self.allow("purchase_history", "export")
        csv = self.client.get(url, {"status": "received", "supplier": vendor.pk, "export": "csv"})
        self.assertContains(csv, "BR-1")
        self.assertNotContains(csv, "BR-2")
        orders.delete()
        self.assertEqual(self.client.get(url, {"export": "xlsx"}).status_code, 403)

    def test_supplier_receipts_and_balances_reconcile_by_order(self):
        supplier = Supplier.objects.create(business_entity=self.business, name="Vendor")
        def receive(number, warehouse, *amounts):
            order = PurchaseOrder.objects.create(supplier=supplier, warehouse=warehouse, number=number, status="partial")
            for amount in amounts:
                GoodsReceipt.objects.create(purchase_order=order, warehouse=warehouse, total=amount)
            return order

        first = receive("ORD-A", self.warehouse, 100, 50)
        credit = receive("ORD-B", self.warehouse, 20)
        receive("ORD-C", self.sibling_warehouse, 900)
        GoodsReceipt.objects.create(purchase_order=first, warehouse=self.sibling_warehouse, total=200)
        for order, amount in ((first, 40), (first, 10), (credit, 20), (None, 500)):
            PurchasePayment.objects.create(purchase_order=order, supplier=supplier, amount=amount)
        for order, amount in ((first, 15), (credit, 3)):
            PurchaseReturn.objects.create(purchase_order=order, supplier=supplier, warehouse=self.warehouse,
                                          reason="Damaged", credit_amount=amount)
        shipments = reverse("reports:report", args=["supplier-purchases"])
        self.allow("supplier_purchases")
        self.assertEqual(self.client.get(shipments).status_code, 403)
        self.allow("receipts")
        self.assertEqual(self.client.get(shipments).context["data"].rows, [["Vendor", 3, 170]])
        url = reverse("reports:report", args=["supplier-balances"])
        self.allow("supplier_balances")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("payments")
        response = self.client.get(url, {"location": self.warehouse.pk})
        self.assertEqual(response.context["data"].rows[0][2:], [170, 70, 18, 85, 3])
        self.assertEqual(self.client.get(url, {"balance": "settled"}).context["data"].rows, [])
        self.assertEqual(self.client.get(url, {"export": "csv"}).status_code, 403)
        self.allow("supplier_balances", "export")
        csv = self.client.get(url, {"export": "csv", "balance": "credit"})
        self.assertContains(csv, "85.00")
        self.assertNotContains(csv, "900.00")
        with self.settings(ERP_STORE_PURCHASING_ENABLED=False):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.plan.modules.remove(PURCHASES)
        self.assertEqual(self.client.get(url).status_code, 403)

    def spending(self):
        today = timezone.localdate()
        rent = ExpenseCategory.objects.create(business_entity=self.business, name="Local rent", is_active=False)
        foreign = ExpenseCategory.objects.create(business_entity=self.other, name="Foreign rent")
        for store, category, amount in ((self.branch, rent, 3), (self.branch, foreign, 800),
                                        (self.sibling, rent, 900)):
            Expense.objects.create(store=store, category=category, amount=amount, expense_date=today)
        return rent, foreign

    def test_expenses_filter_export_and_revocation(self):
        rent, foreign = self.spending()
        url = reverse("reports:report", args=["expense-summary"])
        categories = reverse("reports:report", args=["expenses-by-category"])
        self.allow("expense_summary")
        self.allow("expenses_by_category")
        self.assertEqual(self.client.get(url).status_code, 403)
        grant = self.allow("records")
        for period in ("daily", "weekly", "monthly"):
            response = self.client.get(url, {"period": period, "category": rent.pk})
            self.assertContains(response, "Incomplete totals")
            self.assertNotContains(response, "Foreign rent")
            self.assertEqual(response.context["data"].rows[0][1:], [1, 3])
        self.assertEqual(self.client.get(categories).context["data"].rows, [["Local rent", 1, 3, 100]])
        self.assertEqual(self.client.get(url, {"category": foreign.pk}).status_code, 403)
        self.assertEqual(self.client.get(url, {"export": "csv"}).status_code, 403)
        self.allow("expense_summary", "export")
        self.assertContains(self.client.get(url, {"export": "csv"}), "3.00")
        grant.delete()
        self.assertEqual(self.client.get(url, {"export": "xlsx"}).status_code, 403)
        self.assertEqual(self.client.get(categories).status_code, 403)

    def test_profit_requires_branch_sources_and_reconciles_restock(self):
        self.spending()
        url = reverse("reports:report", args=["profit-and-loss"])
        self.sale.subtotal, self.sale.discount_total, self.sale.tax_total = 28, 3, 1
        self.sale.save()
        item = SaleItem.objects.create(sale=self.sale, variant=self.variant, quantity=2, unit_price=14,
                                       unit_cost=5, gross_amount=28, discount_amount=3, net_amount=24,
                                       tax_amount=1, line_total=25)
        SaleItemAllocation.objects.create(item=item, base_quantity=2)
        refund = SaleReturn.objects.create(sale=self.sale, number="R-02", created_by=self.staff,
                                          reason="Test", refund_amount=12.5, refund_net=12, refund_tax=0.5)
        SaleReturnItem.objects.create(sale_return=refund, sale_item=item, quantity=1, restocked_base_quantity=1,
                                      refund_amount=12.5, net_amount=12, tax_amount=0.5)
        for resource in ("profit_and_loss", "records", "transactions", "returns"):
            self.allow(resource)
        self.allow("transactions", "view_branch")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("returns", "view_branch")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.get(url, {"breakdown": "menu"}).status_code, 403)
        self.allow("stock", "view_cost")
        self.assertEqual([v for _, v in self.client.get(url).context["data"].summary], [12, 7, 3, 4])
        self.assertEqual(self.client.get(url, {"dashboard": 1}).status_code, 403)
        self.allow("profit_and_loss", "export")
        self.assertEqual(self.client.get(url, {"export": "csv"}).status_code, 403)
        self.allow("stock", "export")
        self.assertEqual(self.client.get(url, {"breakdown": "menu"}).context["data"].rows, [])
        item.needs_preparation = True
        item.save(update_fields=["needs_preparation"])
        self.assertContains(self.client.get(url, {"breakdown": "menu"}), "Check recipe / cost")
        self.assertContains(self.client.get(url, {"breakdown": "ingredients", "export": "csv"}), "Ingredient SKU")
        self.assertEqual(self.client.get(url, {"breakdown": "invalid"}).status_code, 403)
        download = self.client.get(url, {"export": "csv"})
        self.assertContains(download, "NET OPERATING PROFIT")
        self.assertContains(download, "Incomplete totals")
        from apps.sales.models import WeighedPackage
        from apps.inventory.models import StockMovement
        WeighedPackage.objects.create(code="1234567890123", variant=self.variant, warehouse=self.warehouse,
            operator=self.staff, gross_g=2000, tare_g=0, rate=14, sale_item=item, packaging_cost=1)
        for location in (self.warehouse, self.sibling_warehouse):
            StockMovement.objects.create(warehouse=location, variant=self.variant, quantity=-1, balance_after=1,
                                         unit_cost=2, movement_type="damaged")
        self.assertEqual([v for _, v in self.client.get(url).context["data"].summary], [12, 6, 5, 1])
        products = self.client.get(url, {"breakdown": "products"}).context["data"]
        # Product contribution excludes the branch's 3 in overhead.
        self.assertEqual(products.rows[0][3:8], [12, 5, 1, 2, 4])
        for i, disposition in enumerate(("unpacked", "voided")):
            WeighedPackage.objects.create(code=f"988888888888{i}", variant=self.variant, warehouse=self.warehouse,
                operator=self.staff, gross_g=500, tare_g=0, rate=14, disposition=disposition,
                closed_at=timezone.now(), packaging_cost=1)
        self.assertEqual([v for _, v in self.client.get(url).context["data"].summary], [12, 6, 6, 0])
        from apps.reports.owner import period_results
        today = timezone.localdate()
        results, _ = period_results(self.branch.business_entity_id, [self.branch.pk], today, today)
        self.assertEqual(results[self.branch.pk], (12, 6, 6, 0))
        self.assertContains(self.client.get(url, {"breakdown": "products", "export": "csv"}), "Contribution")
        with self.settings(ERP_STORE_SALES_READ_ENABLED=False):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.plan.modules.remove(EXPENSES)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_checkout_and_later_refunds_reconcile_by_period(self):
        from uuid import uuid4

        from apps.sales.services import checkout, process_return
        from .factories import make_product, on_hand, stock_in
        from .utils import day_start

        self.enter(self.owner)
        today = timezone.localdate()
        yesterday = today - timedelta(days=1)
        Sale.objects.filter(pk=self.sale.pk).update(created_at=day_start(today - timedelta(days=7)))
        self.branch.vat_rate = 12
        self.branch.prices_include_tax = True
        self.branch.save(update_fields=["vat_rate", "prices_include_tax"])
        variant = make_product(business_entity=self.business, price="120", cost="60", tax="vat")
        stock_in(variant, self.warehouse, 5)
        order = dict(user=self.staff, store=self.branch, warehouse=self.warehouse,
                     lines=[{"variant": variant, "quantity": 2}], idempotency_key=uuid4(),
                     discount_type="amount", discount_value=16, payments=[{"method": "cash", "amount": 250}])
        sale, created = checkout(**order)
        self.assertTrue(created)
        self.assertEqual(checkout(**order), (sale, False))
        self.assertEqual((sale.total, sale.change_given, sale.tax_total), (224, 26, 24))
        self.assertEqual(on_hand(variant, self.warehouse), 3)
        Sale.objects.filter(pk=sale.pk).update(created_at=day_start(yesterday) + timedelta(hours=12))
        item = sale.items.get()
        for condition in (SaleReturnItem.Condition.RESELLABLE, SaleReturnItem.Condition.DAMAGED):
            process_return(sale=sale, user=self.staff, reason="Reconciliation", refund_method="cash",
                           items=[{"sale_item_id": item.pk, "quantity": 1, "condition": condition, "restock": True}])
        self.assertEqual(on_hand(variant, self.warehouse), 4)

        def report(slug, start=today, end=today, **options):
            response = self.client.get(reverse("reports:report", args=[slug]),
                                       {"from": start.isoformat(), "to": end.isoformat(), **options})
            self.assertEqual(response.status_code, 200)
            return response.context["data"]

        self.assertEqual(report("sales-by-payment", yesterday, yesterday).rows, [["Cash", 1, 224]])
        self.assertEqual(report("sales-summary").rows[0][-3:], [0, 224, -224])
        self.assertEqual([v for _, v in report("profit-and-loss", yesterday).summary], [0, -60, 0, -60])
        dashboard = self.client.get(reverse("reports:report", args=["profit-and-loss"]), {
            "dashboard": 1, "from": today.isoformat(), "to": today.isoformat(), "focus": self.branch.pk,
        })
        cards = dashboard.context["cards"]
        self.assertEqual([card["previous"] for card in cards], [200, 80, 0, 80])
        self.assertEqual([card["value"] for card in cards], [-200, -140, 0, -140])
        self.assertEqual([card["value"] + card["previous"] for card in cards], [0, -60, 0, -60])
        for slug in ("sales-by-product", "sales-by-category"):
            self.assertEqual(report(slug, yesterday, yesterday).rows[0][-1], 200)
            self.assertEqual(report(slug).rows[0][-1], -200)
            self.assertEqual(report(slug, yesterday).rows[0][-1], 0)
            self.assertEqual(report(slug, yesterday, yesterday, basis="sale").rows[0][-1], 0)
            self.assertEqual(report(slug, basis="sale").rows, [])
            url = reverse("reports:report", args=[slug])
            self.assertEqual(self.client.get(url, {"basis": "invalid"}).status_code, 403)
            csv = self.client.get(url, {"from": today.isoformat(), "export": "csv"})
            self.assertContains(csv, "-200.00")
        self.assertEqual(report("sales-by-product").rows[0][3:5], [0, 2])

    def test_setup_and_registry_drift(self):
        output = StringIO()
        call_command("prepare_store_reports", stdout=output)
        self.assertIn("18 pages, 36 actions, 0 changes. No grants assigned.", output.getvalue())
        url = reverse("reports:report", args=["sales-summary"])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("sales_summary")
        PageRoute.objects.filter(page=self.pages["reports.sales-summary"]).delete()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_velocity_access_and_stock_scope(self):
        url = reverse("reports:report", args=["stock-movements"])
        self.allow("movements")
        self.allow("stock_movements")
        self.assertEqual(self.client.get(url, {"velocity": 1}).status_code, 403)
        self.allow("stock_current")
        self.assertContains(self.client.get(reverse("reports:index")), "Product movement analysis")
        result = self.client.get(url, {"velocity": 1, "band": "idle"})
        self.assertContains(result, "PIL-LOCAL")
        self.assertNotContains(result, "PIL-FOREIGN")
        self.assertEqual(result.context["rows"][0][4], 3)
        self.allow("stock_movements", "export")
        self.allow("movements", "export")
        self.assertFalse(self.client.get(url, {"velocity": 1}).context["can_export"])
        self.assertEqual(self.client.get(url, {"velocity": 1, "export": "csv"}).status_code, 403)
        for query in ({"location": self.sibling_warehouse.pk}, {"band": "bad"}, {"velocity": 2}):
            self.assertEqual(self.client.get(url, {"velocity": 1, **query}).status_code, 403)

    def test_velocity_days_returns_and_replenishment(self):
        from apps.core.utils import day_start
        from apps.reports.velocity import classify
        self.assertEqual([classify(n, 30, 1) for n in (0, 1, 6, 15)], ["idle", "slow", "steady", "fast"])
        self.assertEqual(classify(0, 30, 0), "unknown")
        self.enter(self.owner)
        url = reverse("reports:report", args=["stock-movements"])
        today = timezone.localdate()
        sale = StockMovement.Type.POS_SALE
        for warehouse, kind, quantity, age in (
                (self.warehouse, sale, -4, 0), (self.warehouse, sale, -1, 0),
                (self.warehouse, sale, -2, 1), (self.warehouse, StockMovement.Type.CUSTOMER_RETURN, 1, 2),
                (self.warehouse, "damaged", -30, 2), (self.warehouse, sale, -10, 4),
                (self.sibling_warehouse, sale, -20, 2)):
            move = StockMovement.objects.create(warehouse=warehouse, variant=self.variant, movement_type=kind,
                                                quantity=quantity, balance_after=3)
            StockMovement.objects.filter(pk=move.pk).update(
                created_at=day_start(today - timedelta(days=age)) + timedelta(hours=12))
        filters = {"velocity": 1, "from": today - timedelta(days=3), "to": today,
                   "priority": "order", "band": "fast"}
        response = self.client.get(url, filters)
        self.assertContains(response, "Review replenishment")
        self.assertEqual(response.context["rows"][0][6:], [2, 7, 1, 6, 2, today])
        self.assertContains(self.client.get(url, dict(filters, export="csv")), "PIL-LOCAL")
        self.assertEqual(self.client.get(url, dict(filters, export="xlsx")).status_code, 200)

    def test_personnel_dashboard_limits_receipts_and_respects_revocation(self):
        self.allow("sales_summary")
        transactions = self.allow("transactions")
        Sale.objects.create(store=self.sibling, warehouse=self.sibling_warehouse, cashier=self.staff,
                            subtotal=33, total=33, number="SIB-OTHER")
        Sale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.owner,
                            subtotal=33, total=33, number="OWNER-OTHER")
        url = reverse("stores:store_management")
        page = self.client.get(url)
        self.assertContains(page, "Personnel dashboard")
        self.assertContains(page, "My pending actions")
        self.assertContains(page, "?monitor=low")
        self.assertNotContains(page, "?monitor=expired")
        self.assertContains(page, "OWN-001")
        self.assertEqual(page.context["my_receipts"], 1)
        self.assertNotContains(page, "SIB-OTHER")
        self.assertNotContains(page, "OWNER-OTHER")
        self.assertNotContains(page, "Net operating profit")
        transactions.delete()
        self.assertNotContains(self.client.get(url), "OWN-001")

    def test_dashboard_activity_days_and_grants(self):
        from .utils import day_start
        self.allow("transactions")
        self.allow("movements")
        grant = self.allow("orders")
        today = timezone.localdate()
        for age in (1, 2):
            receipt = Sale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.staff,
                                          subtotal=20, total=20, number=f"DAY-{age}")
            Sale.objects.filter(pk=receipt.pk).update(created_at=day_start(today - timedelta(days=age)))
        supplier = Supplier.objects.create(business_entity=self.business, name="Coffee vendor")
        for location, code in ((self.warehouse, "LOCAL"), (self.sibling_warehouse, "OTHER")):
            PurchaseOrder.objects.create(supplier=supplier, warehouse=location, number=f"ORDER-{code}")
            StockMovement.objects.create(warehouse=location, variant=self.variant, movement_type="adjustment",
                                         quantity=10, balance_after=10)
        url = reverse("stores:store_management")
        page = self.client.get(url)
        self.assertNotContains(page, "Branch tools")
        self.assertContains(page, "DAY-1")
        self.assertNotContains(page, "DAY-2")
        shortcut = f'data-store-shortcut href="{reverse("purchases:order_list")}"'
        self.assertContains(page, shortcut, count=1)
        self.assertContains(page, "ORDER-LOCAL")
        self.assertNotContains(page, "ORDER-OTHER")
        panels = {p["title"]: p for p in page.context["activity_panels"]}
        self.assertEqual(panels["My receipts"]["yesterday"], 1)
        self.assertEqual(panels["Stock movements"]["today"], 1)
        self.assertEqual(panels["Purchase orders created"]["today"], 1)
        grant.delete()
        restricted = self.client.get(url)
        self.assertNotContains(restricted, "ORDER-LOCAL")
        self.assertNotContains(restricted, shortcut)

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=True)
    def test_dashboard_separate_from_work_queue(self):
        page = BY_KEY["dashboard.home"]
        self.plan.modules.add(*required_modules(page.module, deployment_catalog()))
        dashboard, _ = RegisteredPage.objects.update_or_create(
            key=page.key, defaults={"module_id": page.module, "label": page.label, "is_active": True})
        PageRoute.objects.update_or_create(route_name="dashboard:index", slug="", defaults={"page": dashboard})
        JobPositionPageAccess.objects.create(position=self.position, page=dashboard, is_allowed=True)
        self.allow("transactions")
        self.assertNotContains(self.client.get(reverse("dashboard:index")), "Branch tools")
        work = self.client.get(reverse("stores:store_management"))
        self.assertContains(work, "Branch work queue")
        self.assertContains(work, "Page shortcuts")
        self.assertContains(work, f'data-store-shortcut href="{reverse("sales:sale_list")}"', count=1)
        self.assertNotContains(work, "OWN-001")
        self.assertContains(work, "My pending actions")
        Sale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.owner,
                            number="WIDE-TEST", subtotal=21, total=21)
        url = reverse("dashboard:index")
        summary = self.client.get(url)
        self.assertNotContains(summary, "data-store-shortcut")
        self.assertContains(summary, "OWN-001")
        self.assertNotContains(summary, "WIDE-TEST")
        self.allow("transactions", "view_branch")
        self.assertContains(self.client.get(url), "WIDE-TEST")
