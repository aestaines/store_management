from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.test import TestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from apps.core.test_sidebar import FULL_WORKSPACE, full_workspace
from apps.customers.models import Customer
from apps.expenses.models import Expense
from apps.purchases.models import GoodsReceipt, PurchaseOrder, PurchasePayment, PurchaseReturn
from apps.sales.models import Sale
from apps.stores.models import Store, Warehouse, BusinessEntity
from apps.suppliers.models import Supplier
from apps.treasury.models import FundAccount, FundEntry
from apps.treasury import services as treasury
from apps.stores.business_workspace_session import current_workspace
from .models import Receivable, SupplierSettlement, CustomerCollection


@override_settings(**{**FULL_WORKSPACE, "ERP_OBLIGATIONS_ENABLED": True})
@skipUnlessDBFeature("has_select_for_update")
class ObligationsTests(TestCase):
    def setUp(self):
        self.owner, self.business, self.branch, self.plan = full_workspace()
        self.client.force_login(self.owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})
        self.scope = current_workspace(self.owner, self.client.session)
        self.warehouse = Warehouse.objects.get(store=self.branch)
        self.today = timezone.localdate()
        self.supplier = Supplier.objects.create(business_entity=self.business, name="Local supplier")
        self.customer = Customer.objects.create(business_entity=self.business, name="Local customer")
        self.safe = treasury.create_account(self.scope, self.owner, name="Main safe", kind="cash")
        treasury.fund(self.scope, self.owner, pk=self.safe.pk, key=uuid4(), kind="opening", amount="500", ref="Opening")
        self.order = PurchaseOrder.objects.create(supplier=self.supplier, warehouse=self.warehouse,
            number="PO-LOCAL", status="received", order_date=self.today - timedelta(days=60), total=1500)
        GoodsReceipt.objects.create(purchase_order=self.order, warehouse=self.warehouse, total=600)
        GoodsReceipt.objects.create(purchase_order=self.order, warehouse=self.warehouse, total=400)
        PurchasePayment.objects.create(supplier=self.supplier, purchase_order=self.order, amount=100, reference="Old payment")
        PurchaseReturn.objects.create(supplier=self.supplier, warehouse=self.warehouse, purchase_order=self.order,
                                      reason="Return", credit_amount=50)
        self.ap = reverse("obligations:payables")
        self.ar = reverse("obligations:receivables")

    def post(self, route, **data):
        return self.client.post(reverse("obligations:" + route), {"workspace_revision": self.scope.revision, **data})

    def test_payables_use_receipts_existing_payments_credits_and_atomic_settlement(self):
        response = self.client.get(self.ap)
        self.assertContains(response, "PO-LOCAL")
        self.assertEqual(response.context["total"], Decimal("850"))
        self.assertRedirects(self.post("set_due", order=self.order.pk, due_on=self.today - timedelta(days=35)), self.ap)
        self.assertEqual(dict(self.client.get(self.ap).context["aging"])["31–60 days overdue"], Decimal("850"))
        payload = dict(order=self.order.pk, account=self.safe.pk, key=uuid4(), amount="200",
                       method="cash", reference="Verified AP payment")
        self.assertRedirects(self.post("settle", **payload), self.ap)
        self.assertRedirects(self.post("settle", **payload), self.ap)
        self.assertEqual(PurchasePayment.objects.filter(purchase_order=self.order).count(), 2)
        self.assertEqual(SupplierSettlement.objects.count(), 1)
        self.assertEqual(self.order.balance_due, Decimal("650"))
        self.assertEqual(self.safe.balance, Decimal("300"))
        self.post("settle", **{**payload, "key": uuid4(), "reference": "Insufficient funds", "amount": "400"})
        self.post("settle", **{**payload, "key": uuid4(), "reference": "Too much", "amount": "651"})
        self.post("settle", **{**payload, "key": uuid4(), "reference": "Wrong method", "method": "bank_transfer"})
        self.post("settle", **{**payload, "key": uuid4()})
        self.assertEqual(PurchasePayment.objects.filter(purchase_order=self.order).count(), 2)
        self.assertEqual(self.safe.balance, Decimal("300"))
        self.assertEqual(FundEntry.objects.filter(kind="supplier_pay").count(), 1)
        from apps.purchases.services import record_payment, PurchaseError
        with self.assertRaises(PurchaseError):
            record_payment(supplier=self.supplier, purchase_order=self.order, branch=self.branch,
                           user=self.owner, amount=1, method="cash", reference="Verified AP payment")
        self.assertFalse(Expense.objects.exists())
        detail = self.client.get(self.ap, {"order": self.order.pk})
        self.assertContains(detail, "Verified AP payment")
        self.assertContains(detail, "Not linked to treasury")

    def test_receivable_register_collect_and_settlement(self):
        payload = dict(customer=self.customer.pk, reference="INV-EXT-1", amount="170",
                       issued_on=self.today - timedelta(days=100), due_on=self.today - timedelta(days=95),
                       note="Verified opening customer balance")
        self.assertRedirects(self.post("register", **payload), self.ar)
        self.post("register", **payload)
        Sale.objects.create(store=self.branch, warehouse=self.warehouse, customer=self.customer,
                            number="PAID-POS", subtotal=10, total=10)
        self.post("register", **{**payload, "reference": "PAID-POS"})
        row = Receivable.objects.get()
        self.assertEqual(self.client.get(self.ar).context["total"], Decimal("170"))
        self.assertEqual(dict(self.client.get(self.ar).context["aging"])["91+ days overdue"], Decimal("170"))
        payment = dict(receivable=row.pk, account=self.safe.pk, key=uuid4(), amount="70", reference="RC-1")
        self.assertRedirects(self.post("collect", **payment), self.ar)
        self.post("collect", **payment)
        self.post("collect", **{**payment, "key": uuid4()})
        self.post("collect", **{**payment, "key": uuid4(), "amount": "101", "reference": "RC-2"})
        self.assertEqual(CustomerCollection.objects.count(), 1)
        self.assertEqual(self.safe.balance, Decimal("570"))
        self.assertEqual(self.client.get(self.ar).context["total"], Decimal("100"))
        self.post("collect", **{**payment, "key": uuid4(), "amount": "100", "reference": "RC-3"})
        self.assertEqual(self.client.get(self.ar).context["total"], Decimal("0"))
        self.assertContains(self.client.get(self.ar, {"status": "settled", "receivable": row.pk}), "RC-3")
        self.assertEqual(self.safe.balance, Decimal("670"))
        self.assertEqual(Sale.objects.count(), 1)

    def test_branch_isolation_feature_and_subscription(self):
        sibling = Store.objects.create(business_entity=self.business, name="Sibling", code="SIB")
        wh = Warehouse.objects.create(store=sibling, name="Sibling warehouse", code="SIB")
        sibling_order = PurchaseOrder.objects.create(supplier=self.supplier, warehouse=wh,
            number="PO-HIDDEN", status="received", total=999)
        GoodsReceipt.objects.create(purchase_order=sibling_order, warehouse=wh, total=999)
        foreign = BusinessEntity.objects.create(code="OTHER", registered_name="Other")
        foreign_customer = Customer.objects.create(business_entity=foreign, name="Foreign customer")
        sibling_receivable = Receivable.objects.create(store=sibling, customer=self.customer, reference="Hidden customer invoice",
            issued_on=self.today, due_on=self.today, amount=999, note="Hidden", actor=self.owner)
        self.assertNotContains(self.client.get(self.ap), "PO-HIDDEN")
        self.assertNotContains(self.client.get(self.ar), "Hidden customer invoice")
        self.assertNotContains(self.client.get(self.ar), "Foreign customer")
        self.post("register", customer=foreign_customer.pk, reference="FOREIGN", amount="10",
                  issued_on=self.today, due_on=self.today, note="Foreign")
        self.post("settle", order=sibling_order.pk, account=self.safe.pk, key=uuid4(),
                  amount="1", reference="Sibling", method="cash")
        self.post("collect", receivable=sibling_receivable.pk, account=self.safe.pk, key=uuid4(), amount="1", reference="Sibling")
        self.assertFalse(SupplierSettlement.objects.exists())
        self.assertFalse(CustomerCollection.objects.exists())
        self.assertEqual(Receivable.objects.count(), 1)
        self.assertEqual(self.client.post(reverse("obligations:settle"), {"workspace_revision": "stale"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("obligations:settle") + "?x=1", {"workspace_revision": self.scope.revision}).status_code, 403)
        with override_settings(ERP_OBLIGATIONS_ENABLED=False):
            self.assertEqual(self.client.get(self.ap).status_code, 403)
        self.plan.modules.remove("aes.platform.obligations")
        self.assertEqual(self.client.get(self.ar).status_code, 403)


@override_settings(**{**FULL_WORKSPACE, "ERP_OBLIGATIONS_ENABLED": True})
@skipUnlessDBFeature("has_select_for_update")
class StaffObligationsTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        from apps.core.test_inventory_overview_pilot import InventoryOverviewPilotTests
        from apps.core.action_registry import OBLIGATIONS, OBLIGATION_ACTIONS
        from apps.core.entitlements import deployment_catalog, required_modules
        from apps.core.models import CapabilityAction, ModuleResource, PageRoute, RegisteredPage, ResourceCapability
        from apps.core.page_registry import BY_KEY
        from apps.organization.models import JobPositionCapability, JobPositionPageAccess
        InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules(OBLIGATIONS, deployment_catalog()))
        self.pages, self.caps = {}, {}
        for resource in ("payables", "receivables"):
            key = "obligations." + resource
            page, _ = RegisteredPage.objects.update_or_create(key=key, defaults={
                "module_id": OBLIGATIONS, "label": BY_KEY[key].label, "is_active": True})
            self.pages[resource] = page
            for route in BY_KEY[key].routes:
                PageRoute.objects.update_or_create(route_name=route, slug="", defaults={"page": page})
        for c in OBLIGATION_ACTIONS:
            resource, _ = ModuleResource.objects.get_or_create(module_id=OBLIGATIONS, code=c.resource,
                                                              defaults={"name": c.resource})
            action, _ = CapabilityAction.objects.get_or_create(code=c.action, defaults={"name": c.action})
            cap, _ = ResourceCapability.objects.update_or_create(resource=resource, action=action, defaults={"is_active": True})
            self.caps[c.resource, c.action] = cap
        JobPositionPageAccess.objects.create(position=self.position, page=self.pages["payables"], is_allowed=True)
        JobPositionCapability.objects.create(position=self.position, capability=self.caps["payables", "view"])
        self.client.force_login(self.staff)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})

    def test_view_only_page_and_action_permissions(self):
        response = self.client.get(reverse("obligations:payables"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["tabs"], [("payables", "Accounts payable")])
        self.assertFalse(response.context["can_due"])
        self.assertFalse(response.context["can_settle"])
        self.assertEqual(self.client.get(reverse("obligations:receivables")).status_code, 403)
        self.assertEqual(self.client.post(reverse("obligations:settle"), {
            "workspace_revision": response.context["revision"]}).status_code, 403)
