from io import StringIO


from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.promotions.models import Promotion
from django.utils import timezone
from apps.stores.business_workspace_session import KEY
from . import test_inventory_overview_pilot as fixtures
from .action_registry import PROMOTIONS, PROMOTION_ACTIONS
from .entitlements import deployment_catalog, required_modules
from .models import CapabilityAction, ModuleResource, PageRoute, RegisteredPage, ResourceCapability
from .page_registry import BY_KEY
from .page_action_registry import page_for_action
from .store_promotions import PAGES


@override_settings(ERP_STORE_PROMOTIONS_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True,
                   OTP_LOGIN_INTEGRATION_ENABLED=False)
class StorePromotionTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules(PROMOTIONS, deployment_catalog()))
        self.pages, self.caps = {}, {}
        for key in PAGES:
            definition = BY_KEY[key]
            page, _ = RegisteredPage.objects.update_or_create(
                key=key, defaults={"module_id": definition.module, "label": definition.label, "is_active": True})
            for name in definition.routes:
                PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
            self.pages[key] = page
        for contract in PROMOTION_ACTIONS:
            resource, _ = ModuleResource.objects.get_or_create(
                module_id=contract.module, code=contract.resource, defaults={"name": contract.resource})
            action, _ = CapabilityAction.objects.get_or_create(
                code=contract.action, defaults={"name": contract.action})
            cap, _ = ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
            self.caps[contract.resource, contract.action] = (cap, page_for_action(contract.key))
        self.enter(self.staff)
        self.today = timezone.localdate()
        self.listing = reverse("promotions:list")
        self.revision = self.client.session[KEY]["revision"]

    def enter(self, user):
        self.client.force_login(user)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})

    def allow(self, resource, action="view"):
        cap, key = self.caps[resource, action]
        JobPositionPageAccess.objects.update_or_create(
            position=self.position, page=self.pages[key], defaults={"is_allowed": True})
        return JobPositionCapability.objects.create(position=self.position, capability=cap)

    def offer(self, name, *branches, active=True):
        obj = Promotion.objects.create(
            business_entity=self.business, name=name, starts_on=self.today, ends_on=self.today,
            discount_type="percent", discount_value=10, is_active=active,
        )
        obj.products.add(self.variant.product)
        obj.stores.set(branches)
        return obj

    def test_visibility_and_direct_actions(self):
        local = self.offer("Local offer", self.branch)
        self.offer("Sibling offer", self.sibling)
        shared = self.offer("Shared offer", self.sibling, self.branch)
        self.offer("Business wide")
        self.assertEqual(self.client.get(self.listing).status_code, 403)
        self.allow("offers")
        self.assertContains(self.client.get(reverse("stores:store_management")), self.listing)
        response = self.client.get(self.listing)
        self.assertContains(response, "Local offer")
        self.assertContains(response, "Business wide")
        self.assertNotContains(response, "Sibling offer")
        self.assertNotContains(response, reverse("promotions:create"))
        self.assertNotContains(response, reverse("promotions:report"))
        self.assertEqual(self.client.get(reverse("promotions:create")).status_code, 403)
        self.assertNotContains(self.client.get(reverse("promotions:detail", args=[shared.pk])), self.sibling.name)
        data = {"workspace_revision": self.revision}
        toggle = reverse("promotions:toggle_status", args=[local.pk])
        self.assertEqual(self.client.post(toggle, data).status_code, 403)
        self.allow("offers", "status")
        self.assertEqual(self.client.post(reverse("promotions:toggle_status", args=[shared.pk]), data).status_code, 404)
        self.assertEqual(self.client.post(toggle, data).status_code, 302)
        local.refresh_from_db()
        self.assertFalse(local.is_active)
        self.assertEqual(self.client.post(toggle, data).status_code, 302)
        local.refresh_from_db()
        self.assertFalse(local.is_active)

    def test_draft_scope_activation_and_revocation(self):
        self.allow("offers")
        self.allow("offers", "create")
        url = reverse("promotions:create")
        self.assertContains(self.client.get(url), self.revision)
        self.assertContains(self.client.get(url), "promotion-prices")
        data = {"workspace_revision": self.revision, "name": "Draft", "discount_type": "amount",
                "discount_value": "1", "starts_on": self.today, "ends_on": self.today,
                "products": [self.variant.product_id], "stores": [self.branch.pk]}
        self.assertEqual(self.client.post(url, dict(data, is_active="on")).status_code, 403)
        self.assertEqual(self.client.post(url, dict(data, stores=[self.sibling.pk])).status_code, 200)
        self.assertEqual(self.client.post(url, dict(data, stores=[])).status_code, 200)
        self.assertFalse(Promotion.objects.exists())
        self.assertEqual(self.client.post(url, data).status_code, 302)
        draft = Promotion.objects.get()
        self.assertFalse(draft.is_active)
        self.assertEqual(draft.business_entity_id, self.business.pk)
        self.assertEqual(list(draft.stores.all()), [self.branch])
        toggle = reverse("promotions:toggle_status", args=[draft.pk])
        self.allow("offers", "status")
        self.assertEqual(self.client.post(toggle, {"workspace_revision": "old"}).status_code, 403)
        self.assertEqual(self.client.post(toggle, {"workspace_revision": self.revision}).status_code, 302)
        draft.refresh_from_db()
        self.assertTrue(draft.is_active)
        JobPositionPageAccess.objects.filter(page=self.pages["business.promotions"]).delete()
        self.assertEqual(self.client.post(toggle, {"workspace_revision": self.revision}).status_code, 403)

    def test_report_export_is_independent_and_branch_limited(self):
        self.offer("Branch discount", self.branch)
        self.offer("Elsewhere", self.sibling)
        self.offer("Other discount", self.branch)
        self.allow("performance")
        report = reverse("promotions:report")
        csv = reverse("promotions:report_csv")
        self.assertEqual(self.client.get(self.listing).status_code, 403)
        self.assertNotContains(self.client.get(report), csv)
        self.assertEqual(self.client.get(csv).status_code, 403)
        self.allow("performance", "export")
        self.assertContains(self.client.get(report, {"q": "Branch"}), csv + "?q=Branch")
        self.assertEqual(self.client.get(csv, {"store": self.sibling.pk}).status_code, 403)
        response = self.client.get(csv, {"q": "Branch"})
        self.assertContains(response, "Branch discount")
        self.assertNotContains(response, "Other discount")
        self.assertNotContains(response, "Elsewhere")
        self.plan.modules.remove(PROMOTIONS)
        self.assertEqual(self.client.get(csv).status_code, 403)

    def test_preview_assigns_no_grants(self):
        output = StringIO()
        call_command("prepare_store_promotions", stdout=output)
        self.assertIn("2 pages, 7 actions, 0 changes. No grants assigned.", output.getvalue())
        self.assertEqual(self.client.get(self.listing).status_code, 403)
