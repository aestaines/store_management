from io import StringIO
from uuid import uuid4

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.sales.models import Sale
from apps.stores.models import POSTerminal
from . import test_inventory_overview_pilot as fixtures
from .entitlements import deployment_catalog, required_modules
from .models import CapabilityAction, ModuleResource, PageRoute, RegisteredPage, ResourceCapability
from .store_pos import BY_KEY, PAGE, POS, POS_ACTIONS


@override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, ERP_STORE_SALES_READ_ENABLED=True,
                   ERP_STORE_POS_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
class StorePosTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules(POS, deployment_catalog()))
        self.terminal = POSTerminal.objects.create(store=self.branch, code="01", name="Main till")
        self.other_till = POSTerminal.objects.create(store=self.sibling, code="02", name="Second till")
        self.pos_page, _ = RegisteredPage.objects.update_or_create(
            key=PAGE, defaults={"module_id": POS, "label": "POS Terminal", "is_active": True})
        for name in BY_KEY[PAGE].routes:
            PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": self.pos_page})
        self.caps = {}
        for contract in POS_ACTIONS:
            resource, _ = ModuleResource.objects.get_or_create(
                module_id=POS, code=contract.resource, defaults={"name": "Terminal"})
            action, _ = CapabilityAction.objects.get_or_create(
                code=contract.action, defaults={"name": contract.action})
            self.caps[contract.action], _ = ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
        self.client.force_login(self.staff)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})
        self.pos = reverse("sales:pos")
        self.headers = {}
        self.data = {"key": str(uuid4()), "items": [{"variant_id": self.variant.pk, "quantity": 1}],
                     "payments": [{"method": "cash", "amount": "100.00"}]}

    def allow(self, code):
        return JobPositionCapability.objects.create(position=self.position, capability=self.caps[code])

    def post(self, name, data):
        return self.client.post(reverse("sales:api_" + name), data, content_type="application/json", **self.headers)

    def open_pos(self):
        self.page_access = JobPositionPageAccess.objects.create(
            position=self.position, page=self.pos_page, is_allowed=True)
        self.allow("view")
        response = self.client.get(self.pos)
        self.assertEqual(response.status_code, 200)
        self.headers["HTTP_X_POS_WORKSPACE"] = response.context["config"]["workspaceRevision"]
        return response

    def acquire(self):
        response = self.post("terminal_acquire", {"terminal_id": self.terminal.pk})
        self.assertEqual(response.status_code, 200)
        self.headers.update(HTTP_X_POS_TERMINAL=str(self.terminal.pk), HTTP_X_POS_LEASE=response.json()["token"])

    def test_open_requires_page_and_action_and_does_not_allow_charging(self):
        self.assertEqual(self.client.get(self.pos).status_code, 403)
        response = self.open_pos()
        self.assertContains(response, "Preview only")
        self.assertContains(self.client.get(reverse("stores:store_management")), self.pos)
        self.assertNotContains(self.client.get(reverse("sales:api_terminal_options")), "Second till")
        self.assertEqual(self.post("terminal_acquire", {"terminal_id": self.other_till.pk}).status_code, 400)
        self.acquire()
        self.assertEqual(self.post("checkout", self.data).status_code, 403)
        self.assertEqual(self.post("payment_proof_upload", {}).status_code, 403)
        self.assertEqual(self.post("hold", self.data).status_code, 403)
        self.page_access.delete()
        self.assertEqual(self.client.get(self.pos).status_code, 403)
        self.assertFalse(Sale.objects.exists())

    def test_lease_cash_checkout_retry_and_revoke(self):
        grant = self.allow("checkout")
        self.assertEqual(self.client.get(self.pos).status_code, 403)
        self.assertTrue(self.open_pos().context["config"]["canCheckout"])
        self.assertEqual(self.post("checkout", self.data).status_code, 403)
        self.acquire()
        for duplicate in (False, True):
            response = self.post("checkout", self.data)
            self.assertEqual(response.status_code, 200, response.content[:300])
            self.assertEqual(response.json()["duplicate"], duplicate)
        sale = Sale.objects.get()
        self.assertEqual((sale.cashier, sale.store, sale.terminal), (self.staff, self.branch, self.terminal))
        receipt = self.client.get(response.json()["receipt_url"])
        self.assertContains(receipt, 'id="new-sale"')
        self.assertContains(receipt, f'href="{self.pos}"')
        fresh = self.client.get(self.pos)
        self.assertEqual(fresh.context["config"]["initial"]["items"], [])
        options = self.client.get(reverse("sales:api_terminal_options")).json()["terminals"]
        self.assertTrue(next(t for t in options if t["id"] == self.terminal.pk)["owned_by_me"])
        grant.delete()
        self.assertEqual(self.post("checkout", dict(self.data, key=str(uuid4()))).status_code, 403)
        self.assertEqual(Sale.objects.count(), 1)

    def test_switch_and_stale_tab_are_denied(self):
        self.allow("checkout")
        self.open_pos()
        self.acquire()
        self.client.post(self.switch, {"branch": self.sibling.pk})
        self.assertEqual(self.client.get(self.pos).status_code, 403)
        self.client.post(self.switch, {"branch": self.branch.pk})
        self.assertEqual(self.post("checkout", self.data).status_code, 403)
        self.plan.modules.remove(POS)
        self.assertEqual(self.client.get(self.pos).status_code, 403)
        self.assertFalse(Sale.objects.exists())

    def test_preparation_does_not_grant(self):
        output = StringIO()
        call_command("prepare_store_pos", stdout=output)
        self.assertIn("1 pages, 2 actions, 0 changes. No grants assigned.", output.getvalue())
        self.assertEqual(self.client.get(self.pos).status_code, 403)
