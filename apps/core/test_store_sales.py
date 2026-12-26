from io import StringIO
from uuid import uuid4

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.sales.models import Payment, PaymentProof, Sale, SaleReturn, SuspendedSale
from . import test_inventory_overview_pilot as fixtures
from .action_registry import SALES, SALES_ACTIONS
from .entitlements import deployment_catalog, required_modules
from .models import CapabilityAction, ModuleResource, PageRoute, RegisteredModule, RegisteredPage, ResourceCapability
from .page_registry import BY_KEY
from .page_action_registry import page_for_action
from .store_sales import PAGES


@override_settings(ERP_STORE_SALES_READ_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True,
                   OTP_LOGIN_INTEGRATION_ENABLED=False)
class StoreSalesTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules(SALES, deployment_catalog()))
        self.pages, self.caps = {}, {}
        module = RegisteredModule.objects.get(pk=SALES)
        for key in PAGES:
            definition = BY_KEY[key]
            page, _ = RegisteredPage.objects.update_or_create(
                key=key, defaults={"module": module, "label": definition.label, "is_active": True})
            for name in definition.routes:
                PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
            self.pages[key] = page
        for contract in SALES_ACTIONS:
            resource, _ = ModuleResource.objects.get_or_create(
                module=module, code=contract.resource, defaults={"name": contract.resource})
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

    def test_page_and_action_are_both_required(self):
        url = reverse("sales:sale_list")
        self.assertEqual(self.client.get(url).status_code, 403)
        grant = self.allow("transactions")
        home = self.client.get(reverse("stores:store_management"))
        self.assertContains(home, url)
        group = next(g for g in home.context["store_groups"] if g["label"] == "Sales")
        self.assertEqual([link["href"] for link in group["links"]], [url])
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(self.client.get(url, {"store": self.sibling.pk}).status_code, 403)
        self.assertIn("no-store", self.client.get(url)["Cache-Control"])
        grant.delete()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("transactions")
        JobPositionPageAccess.objects.filter(position=self.position, page=self.pages["sales.transactions"]).delete()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_branch_access_is_additive_and_revocable(self):
        peer = Sale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.owner,
                                   subtotal=25, total=25, number="PEER-001")
        other = Sale.objects.create(store=self.sibling, warehouse=self.sibling_warehouse, cashier=self.staff,
                                    subtotal=25, total=25, number="OTHER-001")
        url = reverse("sales:sale_list")
        detail = reverse("sales:sale_detail", args=[peer.pk])
        extra = self.allow("transactions", "view_branch")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("transactions")
        response = self.client.get(url)
        self.assertContains(response, "PEER-001")
        self.assertNotContains(response, "OTHER-001")
        self.assertEqual(self.client.get(reverse("sales:sale_detail", args=[other.pk])).status_code, 404)
        self.assertContains(self.client.get(detail), "PEER-001")
        extra.delete()
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertContains(self.client.get(url), "OWN-001")
        self.assertNotContains(self.client.get(url), "PEER-001")
        self.client.post(self.switch, {"branch": self.sibling.pk})
        self.assertNotContains(self.client.get(url), "OWN-001")
        self.plan.modules.remove(SALES)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_holds_returns_and_proof_are_separate_read_only_pages(self):
        hold = SuspendedSale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.staff,
                                             label="LOCAL-HOLD", cart=["PRIVATE-CART"])
        self.allow("held")
        response = self.client.get(reverse("sales:hold_list"))
        self.assertContains(response, "LOCAL-HOLD")
        self.assertNotContains(response, "PRIVATE-CART")
        self.assertEqual(self.client.post(reverse("sales:hold_discard", args=[hold.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("sales:return_list")).status_code, 403)
        self.allow("returns")
        record = SaleReturn.objects.create(sale=self.sale, number="RET-001", created_by=self.staff, reason="Test")
        self.assertContains(self.client.get(reverse("sales:return_list")), "RET-001")
        self.assertContains(self.client.get(reverse("sales:return_detail", args=[record.pk])), "RET-001")
        self.assertEqual(self.client.post(reverse("sales:return_create", args=[self.sale.pk])).status_code, 403)
        payment = Payment.objects.create(sale=self.sale, amount=25, method="gcash")
        proof = PaymentProof.objects.create(store=self.branch, payment=payment, uploaded_by=self.staff,
                                            amount=25, method="gcash", checkout_key=uuid4(), payment_key=uuid4(),
                                            image="private.jpg", reference="SECRET-REF")
        self.allow("payment_proofs")
        response = self.client.get(reverse("sales:payment_proof_list"))
        self.assertContains(response, "OWN-001")
        self.assertNotContains(response, "private.jpg")
        self.assertNotContains(response, "SECRET-REF")
        self.assertEqual(self.client.get(reverse("sales:payment_proof_image", args=[proof.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("sales:payment_proof_approve", args=[proof.pk])).status_code, 403)

    def test_invoice_series_is_owner_only(self):
        url = reverse("sales:invoice_series_list")
        self.allow("invoice_series")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.enter(self.owner)
        self.assertContains(self.client.get(url), "Invoice series")
        self.assertEqual(self.client.get(reverse("sales:invoice_series_create")).status_code, 403)

    def test_prepare_preview(self):
        out = StringIO()
        call_command("prepare_store_sales", stdout=out)
        self.assertIn("5 pages, 12 actions, 0 changes. No grants assigned.", out.getvalue())
