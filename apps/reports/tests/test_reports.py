import io
import uuid
from decimal import Decimal

from django.urls import reverse

from apps.core.factories import make_product, make_store, stock_in
from apps.core.testing import RoleTestCase
from apps.expenses.models import Expense, ExpenseCategory
from apps.reports.registry import REPORTS, allowed
from apps.sales import services

D = Decimal


class ReportBase(RoleTestCase):
    def setUp(self):
        self.store, self.wh = make_store()
        self.item = make_product("Shampoo", price="112.00", cost="60.00")
        stock_in(self.item, self.wh, 10)
        # sold 2 (gross 224, VAT 24, net 200, cost 120) then 1 refunded (112 incl. 12 VAT, restocked)
        self.sale, _ = services.checkout(user=self.cashier, store=self.store, warehouse=self.wh, idempotency_key=uuid.uuid4(),
                                         lines=[{"variant": self.item, "quantity": D("2")}], payments=[{"method": "cash", "amount": "300"}])
        line = self.sale.items.get()
        services.process_return(sale=self.sale, user=self.manager, reason="Defect", refund_method="cash",
                                items=[{"sale_item_id": line.pk, "quantity": D("1"), "condition": "resellable", "restock": True}])
        cat = ExpenseCategory.objects.create(name="Supplies")
        Expense.objects.create(store=self.store, category=cat, amount=D("30.00"), created_by=self.accountant)

    def run_report(self, slug, user=None, **params):
        self.client.force_login(user or self.accountant)
        return self.client.get(reverse("reports:report", args=[slug]), params)


class ReportContentTests(ReportBase):
    def test_profit_and_loss_separates_revenue_profit_and_cash(self):
        data = self.run_report("profit-and-loss").context["data"]
        summary = dict(data.summary)
        self.assertEqual(summary["Net sales (revenue)"], D("100.00"))       # 200 sold - 100 refunded, both excluding VAT
        self.assertEqual(summary["Gross profit"], D("40.00"))                # 100 - (120 - 60 restocked)
        self.assertEqual(summary["Expenses"], D("30.00"))
        self.assertEqual(summary["Net operating profit"], D("10.00"))
        rows = {r[0]: r[1] for r in data.rows}
        self.assertEqual(rows["Total billed to customers"], D("224.00"))
        self.assertEqual(rows["Net billed after refunds (NOT profit)"], D("112.00"))
        self.assertIn("not profit", data.note.lower())
        self.assertIn("may differ from actual cash collections", data.note.lower())

    def test_sales_summary_groups_by_period(self):
        data = self.run_report("sales-summary", period="daily").context["data"]
        self.assertEqual(len(data.rows), 1)
        _, count, gross, disc, tax, billed, refunds, net = data.rows[0]
        self.assertEqual((count, gross, disc, tax, billed, refunds, net), (1, D("224.00"), D("0.00"), D("24.00"), D("224.00"), D("112.00"), D("112.00")))
        for period in ("weekly", "monthly", "annual"):
            self.assertEqual(len(self.run_report("sales-summary", period=period).context["data"].rows), 1)

    def test_other_sales_reports(self):
        product = self.run_report("sales-by-product").context["data"].rows[0]
        self.assertEqual((product[1], product[3], product[4], product[5], product[6]), ("Shampoo", D("2.000"), D("1.000"), D("200.00"), D("100.00")))
        self.assertEqual(self.run_report("sales-by-cashier").context["data"].rows[0][:3], ["cashier", 1, D("224.00")])
        pay = self.run_report("sales-by-payment").context["data"].rows[0]
        self.assertEqual((pay[0], pay[2]), ("Cash", D("224.00")))
        self.assertEqual(self.run_report("sales-by-category").context["data"].rows[0][0], "General")

    def test_inventory_reports(self):
        rows = self.run_report("inventory-valuation").context["data"]
        self.assertEqual(dict(rows.summary)["Total inventory value"], D("540.00"))  # 9 left at cost 60
        self.assertEqual(self.run_report("stock-current").context["data"].rows[0][3], D("9"))
        self.assertEqual(len(self.run_report("low-stock").context["data"].rows), 0)
        self.assertEqual(len(self.run_report("out-of-stock").context["data"].rows), 0)
        moves = self.run_report("stock-movements").context["data"].rows
        self.assertEqual(sorted(m[4] for m in moves), ["Customer return", "Opening stock", "POS sale"])

    def test_future_dates_give_empty_reports(self):
        data = self.run_report("sales-summary", **{"from": "2999-01-01", "to": "2999-01-31"}).context["data"]
        self.assertEqual(data.rows, [])

    def test_purchase_reports_render(self):
        for slug in ("purchase-history", "supplier-purchases", "supplier-balances", "expiring", "damaged"):
            self.assertEqual(self.run_report(slug).status_code, 200, slug)


class ExportAndAccessTests(ReportBase):
    def test_csv_and_excel_exports(self):
        csv_resp = self.run_report("sales-by-product", export="csv")
        self.assertEqual(csv_resp["Content-Type"], "text/csv; charset=utf-8")
        text = csv_resp.content.decode("utf-8-sig")
        self.assertTrue(text.startswith("SKU,Product"))
        self.assertIn("Shampoo", text)
        xlsx = self.run_report("profit-and-loss", export="xlsx")
        from openpyxl import load_workbook

        sheet = load_workbook(io.BytesIO(xlsx.content)).active
        self.assertEqual(sheet.freeze_panes, "A2")
        self.assertEqual(sheet.auto_filter.ref, sheet.dimensions)
        labels = [sheet.cell(row=r, column=1).value for r in range(1, sheet.max_row + 1)]
        self.assertIn("NET OPERATING PROFIT", labels)

    def test_role_access(self):
        for user, financial, sales in ((self.accountant, 200, 200), (self.manager, 403, 200), (self.cashier, 403, 403), (self.inventory, 403, 403)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("reports:report", args=["profit-and-loss"])).status_code, financial, user.username)
            self.assertEqual(self.client.get(reverse("reports:report", args=["sales-summary"])).status_code, sales, user.username)
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse("reports:report", args=["supplier-balances"])).status_code, 200)  # managers manage purchases
        self.assertEqual(self.client.get(reverse("reports:report", args=["nope"])).status_code, 404)

    def test_index_lists_only_allowed_reports(self):
        self.client.force_login(self.manager)
        groups = self.client.get(reverse("reports:index")).context["groups"]
        titles = [r.title for rs in groups.values() for r in rs]
        self.assertIn("Sales summary", titles)
        self.assertNotIn("Profit and loss", titles)
        self.assertEqual(self.client.get(reverse("reports:index")).status_code, 200)

    def test_cost_valuation_needs_cost_permission(self):
        valuation = next(r for r in REPORTS if r.slug == "inventory-valuation")
        self.assertTrue(allowed(self.accountant, valuation))
        self.assertFalse(allowed(self.inventory, valuation))
        self.assertFalse(allowed(self.cashier, valuation))
