import io
from decimal import Decimal

from django.urls import reverse
from openpyxl import load_workbook

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import UserStoreAssignment
from apps.core.factories import make_product, make_store, stock_in
from apps.core.testing import RoleTestCase
from apps.expenses.models import Expense, ExpenseCategory
from apps.purchases.models import GoodsReceipt, PurchaseOrder
from apps.sales.models import Payment, Sale, SaleItem, SaleReturn
from apps.stores.workspace import KEY
from apps.suppliers.models import Supplier


class ReportScopeTests(RoleTestCase):
    def setUp(self):
        self.a = create_business_entity(owner=self.accountant, code="A", registered_name="Alpha")
        self.b = create_business_entity(owner=self.owner, code="B", registered_name="Beta")
        self.first, self.floor = make_store("MAIN", business_entity=self.a)
        self.second, self.back = make_store("EAST", is_default=False, business_entity=self.a)
        self.remote, self.other = make_store("FAR", is_default=False, business_entity=self.b)
        self.accountant.store = self.first
        self.accountant.save(update_fields=["store"])
        for store in (self.first, self.second, self.remote):
            UserStoreAssignment.objects.create(user=self.accountant, store=store)
        self.item = make_product("Local", business_entity=self.a)
        self.foreign = make_product("Outside", business_entity=self.b)
        for wh, variant, amount in ((self.floor, self.item, 10), (self.back, self.item, 20),
                                    (self.other, self.foreign, 80)):
            stock_in(variant, wh, amount)
            sale = Sale.objects.create(store=wh.store, warehouse=wh, subtotal=amount, total=amount)
            SaleItem.objects.create(sale=sale, variant=variant, sku=variant.sku, product_name=wh.store.code,
                                    quantity=1, unit_price=amount, gross_amount=amount, net_amount=amount,
                                    line_total=amount)
            Payment.objects.create(sale=sale, method="cash", amount=amount)
            SaleReturn.objects.create(sale=sale, reason="Returned", refund_amount=amount // 10,
                                      refund_net=amount // 10)
            category, _ = ExpenseCategory.objects.get_or_create(business_entity=wh.store.business_entity, name="Rent")
            Expense.objects.create(store=wh.store, category=category, amount=amount // 5)
        self.client.force_login(self.accountant)

    def report(self, slug, **params):
        return self.client.get(reverse("reports:report", args=[slug]), params)

    def switch(self, store):
        self.client.post(reverse("stores:workspace_switch"), {"branch": store.pk})

    def test_workspace_drives_sales_refunds_cash_and_expenses(self):
        self.switch(self.second)
        summary, = self.report("sales-summary").context["data"].rows
        self.assertEqual(summary[1:], [1, 20, 0, 0, 20, 2, 18])
        self.assertEqual(self.report("sales-by-payment").context["data"].rows, [["Cash", 1, 20]])
        data = self.report("profit-and-loss").context["data"]
        self.assertEqual(dict(data.summary)["Net operating profit"], Decimal("14"))
        self.accountant.refresh_from_db()
        self.assertEqual(self.accountant.store_id, self.first.pk)

    def test_exports_follow_workspace_even_with_unrelated_query_parameters(self):
        self.switch(self.second)
        for fmt in ("csv", "xlsx"):
            response = self.report("sales-by-product", export=fmt, store=self.remote.pk)
            self.assertEqual(response.status_code, 200)
            if fmt == "xlsx":
                sheet = load_workbook(io.BytesIO(response.content)).active
                self.assertEqual([row[1] for row in list(sheet.values)[1:]], ["EAST"])
            else:
                self.assertContains(response, "EAST")
                self.assertNotContains(response, "MAIN")
                self.assertNotContains(response, "FAR")

    def test_membership_and_assignment_are_both_required(self):
        session = self.client.session
        session[KEY] = self.remote.pk
        session.save()
        self.assertEqual(self.report("sales-summary").status_code, 403)
        self.switch(self.second)
        UserStoreAssignment.objects.filter(user=self.accountant, store=self.second).delete()
        self.assertEqual(self.report("sales-by-product", export="csv").status_code, 403)
        self.assertEqual(self.client.get(reverse("reports:index")).status_code, 403)

    def test_mismatched_receipts_are_excluded_from_totals_and_lines(self):
        Sale.objects.create(store=self.first, warehouse=self.other, subtotal=50, total=50)
        bad = Sale.objects.create(store=self.first, warehouse=self.floor, subtotal=40, total=40)
        SaleItem.objects.create(sale=bad, variant=self.foreign, product_name="Wrong business",
                                quantity=1, unit_price=40, gross_amount=40, net_amount=40, line_total=40)
        row, = self.report("sales-summary").context["data"].rows
        self.assertEqual(row[5], 10)
        self.assertNotContains(self.report("sales-by-product"), "Wrong business")

    def test_inventory_is_limited_to_selected_branch_and_business(self):
        row, = self.report("stock-current").context["data"].rows
        self.assertEqual((row[0], row[3]), (self.item.sku, 10))
        self.switch(self.second)
        row, = self.report("stock-movements").context["data"].rows
        self.assertEqual(row[5], 20)
        self.assertNotContains(self.report("inventory-valuation"), self.foreign.sku)

    def test_purchase_history_is_branch_specific_and_balances_are_business_wide(self):
        supplier = Supplier.objects.create(name="Local vendor", business_entity=self.a)
        outside = Supplier.objects.create(name="Foreign vendor", business_entity=self.b)
        for wh, vendor in ((self.floor, supplier), (self.back, supplier), (self.other, outside)):
            order = PurchaseOrder.objects.create(number=wh.store.code, warehouse=wh, supplier=vendor)
            GoodsReceipt.objects.create(warehouse=wh, purchase_order=order, total=30)
        row, = self.report("purchase-history").context["data"].rows
        self.assertEqual(row[0], "MAIN")
        row, = self.report("supplier-balances").context["data"].rows
        self.assertEqual((row[0], row[-1]), ("Local vendor", 60))
