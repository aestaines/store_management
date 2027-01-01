"""Live authorization, navigation and write contracts for the shared module."""
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse

from apps.core import test_inventory_overview_pilot as fixtures
from apps.core.action_registry import TREASURY, TREASURY_ACTIONS
from apps.core.entitlements import deployment_catalog, required_modules
from apps.core.models import CapabilityAction, ModuleResource, PageRoute, RegisteredPage, ResourceCapability
from apps.core.page_registry import BY_KEY
from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.stores.business_workspace_session import KEY
from .models import FundAccount


@override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, ERP_TREASURY_ENABLED=True,
                   OTP_LOGIN_INTEGRATION_ENABLED=False)
@skipUnlessDBFeature("has_select_for_update")
class TreasuryWorkspaceTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules(TREASURY, deployment_catalog()))
        self.caps = {}
        self.pages = {}
        for key in ("treasury.funds", "treasury.expenses"):
            page, _ = RegisteredPage.objects.update_or_create(
                key=key, defaults={"module_id": TREASURY, "label": BY_KEY[key].label, "is_active": True})
            self.pages[key] = page
            for route in BY_KEY[key].routes:
                PageRoute.objects.update_or_create(route_name=route, slug="", defaults={"page": page})
        for contract in TREASURY_ACTIONS:
            resource, _ = ModuleResource.objects.get_or_create(module_id=TREASURY, code=contract.resource,
                                                               defaults={"name": contract.resource})
            action, _ = CapabilityAction.objects.get_or_create(code=contract.action, defaults={"name": contract.action})
            cap, _ = ResourceCapability.objects.update_or_create(resource=resource, action=action, defaults={"is_active": True})
            self.caps[contract.resource, contract.action] = cap
        self.enterContext(patch("apps.core.page_authorization.DELEGABLE_PAGES",
                                frozenset({"inventory.overview", *self.pages})))
        self.client.force_login(self.staff)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})
        self.url = reverse("treasury:index")

    def allow(self, resource, action):
        JobPositionCapability.objects.create(position=self.position, capability=self.caps[resource, action])

    def test_page_and_action_distinct_and_revision_guard(self):
        self.assertEqual(self.client.get(self.url).status_code, 403)
        JobPositionPageAccess.objects.create(position=self.position, page=self.pages["treasury.funds"], is_allowed=True)
        self.allow("funds", "view")
        response = self.client.get(self.url)
        self.assertContains(response, "Available in this branch")
        revision = response.context["revision"]
        create = reverse("treasury:account_create")
        self.assertEqual(self.client.post(create, {"workspace_revision": revision, "name": "Safe", "kind": "cash"}).status_code, 403)
        self.allow("funds", "create")
        self.assertEqual(self.client.post(create, {"workspace_revision": "stale", "name": "Safe", "kind": "cash"}).status_code, 403)
        self.assertEqual(self.client.post(create, {"workspace_revision": revision, "name": "Safe", "kind": "cash"}).status_code, 302)
        self.assertTrue(FundAccount.objects.filter(store=self.branch, name="Safe").exists())
        self.assertFalse(FundAccount.objects.filter(store=self.sibling, name="Safe").exists())
        self.plan.modules.remove(TREASURY)
        self.assertEqual(self.client.get(self.url).status_code, 403)
