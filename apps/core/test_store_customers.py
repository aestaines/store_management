from io import StringIO


from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.customers.models import Customer
from . import test_inventory_overview_pilot as fixtures
from .action_registry import CUSTOMERS, CUSTOMER_ACTIONS
from .entitlements import deployment_catalog, required_modules
from .models import CapabilityAction, ModuleResource, PageRoute, RegisteredPage, ResourceCapability
from .page_registry import BY_KEY
from .page_action_registry import page_for_action
from .store_customers import PAGES


@override_settings(ERP_STORE_CUSTOMERS_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True,
                   OTP_LOGIN_INTEGRATION_ENABLED=False)
class CustomerDirectoryTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules(CUSTOMERS, deployment_catalog()))
        self.pages, self.caps = {}, {}
        for key in PAGES:
            definition = BY_KEY[key]
            page, _ = RegisteredPage.objects.update_or_create(
                key=key, defaults={"module_id": definition.module, "label": definition.label, "is_active": True})
            for name in definition.routes:
                PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
            self.pages[key] = page
        for contract in CUSTOMER_ACTIONS:
            resource, _ = ModuleResource.objects.get_or_create(
                module_id=contract.module, code=contract.resource, defaults={"name": contract.resource})
            action, _ = CapabilityAction.objects.get_or_create(
                code=contract.action, defaults={"name": contract.action})
            cap, _ = ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
            self.caps[contract.resource, contract.action] = (cap, page_for_action(contract.key))
        self.enter(self.staff)
        self.local = Customer.objects.create(business_entity=self.business, name="Local customer")
        self.foreign = Customer.objects.create(business_entity=self.other, name="Foreign customer")

    def enter(self, user):
        self.client.force_login(user)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})

    def allow(self, resource, action="view"):
        cap, key = self.caps[resource, action]
        JobPositionPageAccess.objects.update_or_create(
            position=self.position, page=self.pages[key], defaults={"is_allowed": True})
        return JobPositionCapability.objects.create(position=self.position, capability=cap)

    def tokens(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.content[:300])
        return dict(workspace_revision=response.context["revision"], version=response.context["version"])

    def test_directory_and_contact_creation(self):
        home = reverse("stores:store_management")
        url = reverse("customers:customer_list")
        create = reverse("customers:customer_create")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("directory")
        self.assertContains(self.client.get(home), url)
        self.assertContains(self.client.get(url), self.local.name)
        self.assertNotContains(self.client.get(url), self.foreign.name)
        self.assertEqual(self.client.get(reverse("customers:customer_detail", args=[self.foreign.pk])).status_code, 404)
        self.assertEqual(self.client.get(create).status_code, 403)
        self.allow("directory", "create")
        data = dict(self.tokens(create), name="New contact")
        for key in ("business_entity", "loyalty_points", "discount_percent", "is_active"):
            self.assertEqual(self.client.post(create, {**data, key: "1"}).status_code, 403)
        self.assertEqual(self.client.post(create, data).status_code, 302)
        obj = Customer.objects.get(name="New contact")
        self.assertEqual(obj.business_entity, self.business)
        self.assertEqual(obj.discount_percent, 0)

    def test_contact_edits_and_permission_revocation(self):
        self.local.discount_percent = 7
        self.local.bnpc_id_verified = True
        self.local.save()
        self.allow("directory")
        self.allow("directory", "update")
        url = reverse("customers:customer_edit", args=[self.local.pk])
        self.assertNotContains(self.client.get(url), 'name="discount_percent"')
        data = dict(self.tokens(url), name="Edited")
        self.assertEqual(self.client.post(url, dict(data, discount_percent="8")).status_code, 403)
        self.assertEqual(self.client.post(url, dict(data, bnpc_id_verified="on")).status_code, 403)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.local.refresh_from_db()
        self.assertEqual(self.local.discount_percent, 7)
        self.assertTrue(self.local.bnpc_id_verified)
        grant = self.allow("directory", "discount")
        self.assertContains(self.client.get(url), 'name="discount_percent"')
        data = dict(self.tokens(url), name="Edited", discount_percent="8")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.local.refresh_from_db()
        self.assertEqual(self.local.discount_percent, 8)
        data.update(self.tokens(url))
        grant.delete()
        self.assertEqual(self.client.post(url, data).status_code, 403)

    def test_status_needs_fresh_form_and_separate_grant(self):
        self.allow("directory")
        detail = reverse("customers:customer_detail", args=[self.local.pk])
        toggle = reverse("customers:customer_toggle", args=[self.local.pk])
        data = self.tokens(detail)
        self.assertEqual(self.client.post(toggle, data).status_code, 403)
        self.allow("directory", "status")
        self.assertEqual(self.client.post(toggle, dict(data, workspace_revision="old")).status_code, 403)
        self.assertEqual(self.client.post(toggle, data).status_code, 302)
        self.assertEqual(self.client.post(toggle, data).status_code, 403)
        self.local.refresh_from_db()
        self.assertFalse(self.local.is_active)

    def test_setup_is_preview_only(self):
        out = StringIO()
        call_command("prepare_store_customers", stdout=out)
        self.assertIn("1 pages, 6 actions, 0 changes. No grants assigned.", out.getvalue())
