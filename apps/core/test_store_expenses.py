from io import StringIO


from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.expenses.models import ExpenseCategory, Expense
from apps.stores.business_workspace_session import KEY
from . import test_inventory_overview_pilot as fixtures
from .action_registry import EXPENSES, EXPENSE_ACTIONS
from .entitlements import deployment_catalog, required_modules
from .models import CapabilityAction, ModuleResource, PageRoute, RegisteredPage, ResourceCapability
from .page_registry import BY_KEY
from .page_action_registry import page_for_action
from .store_expenses import PAGES


@override_settings(ERP_STORE_EXPENSES_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True,
                   OTP_LOGIN_INTEGRATION_ENABLED=False)
class StoreExpenseTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules(EXPENSES, deployment_catalog()))
        self.pages, self.caps = {}, {}
        for key in PAGES:
            definition = BY_KEY[key]
            page, _ = RegisteredPage.objects.update_or_create(
                key=key, defaults={"module_id": definition.module, "label": definition.label, "is_active": True})
            for name in definition.routes:
                PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
            self.pages[key] = page
        for contract in EXPENSE_ACTIONS:
            resource, _ = ModuleResource.objects.get_or_create(
                module_id=contract.module, code=contract.resource, defaults={"name": contract.resource})
            action, _ = CapabilityAction.objects.get_or_create(
                code=contract.action, defaults={"name": contract.action})
            cap, _ = ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
            self.caps[contract.resource, contract.action] = (cap, page_for_action(contract.key))
        self.enter(self.staff)
        self.local = ExpenseCategory.objects.create(business_entity=self.business, name="Fuel")
        self.foreign = ExpenseCategory.objects.create(business_entity=self.other, name="Outside fuel")
        self.record = Expense.objects.create(store=self.branch, category=self.local, amount=15, payee="Main petrol")
        self.other_record = Expense.objects.create(store=self.sibling, category=self.local, amount=18, payee="Other petrol")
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

    def test_view_and_mutations_are_independent_and_revocable(self):
        listing = reverse("expenses:expense_list")
        create = reverse("expenses:expense_create")
        edit = reverse("expenses:expense_edit", args=[self.record.pk])
        delete = reverse("expenses:expense_delete", args=[self.record.pk])
        receipt = reverse("expenses:expense_receipt", args=[self.record.pk])
        home = reverse("stores:store_management")
        self.assertEqual(self.client.get(listing).status_code, 403)
        self.allow("records")
        self.assertContains(self.client.get(home), listing)
        response = self.client.get(listing)
        self.assertContains(response, self.record.payee)
        self.assertNotContains(response, self.other_record.payee)
        for url in (create, edit, receipt, reverse("expenses:category_list")):
            self.assertNotContains(response, url)
            self.assertEqual(self.client.get(url).status_code, 403)
        data = {"workspace_revision": self.revision}
        self.assertEqual(self.client.post(delete, data).status_code, 403)
        self.allow("records", "update")
        self.assertEqual(self.client.get(edit).status_code, 200)
        self.assertEqual(self.client.get(reverse("expenses:expense_edit", args=[self.other_record.pk])).status_code, 404)
        self.allow("records", "delete")
        self.assertEqual(self.client.post(delete, {"workspace_revision": "old"}).status_code, 403)
        JobPositionPageAccess.objects.filter(page=self.pages["business.expenses"]).delete()
        self.assertEqual(self.client.post(delete, data).status_code, 403)
        self.assertTrue(Expense.objects.filter(pk=self.record.pk).exists())

    def test_category_grants_do_not_give_financial_access(self):
        listing = reverse("expenses:category_list")
        create = reverse("expenses:category_create")
        self.allow("categories")
        self.assertContains(self.client.get(reverse("stores:store_management")), listing)
        response = self.client.get(listing)
        self.assertContains(response, self.local.name)
        self.assertNotContains(response, self.foreign.name)
        self.assertEqual(self.client.get(reverse("expenses:expense_list")).status_code, 403)
        data = {"workspace_revision": self.revision, "name": self.foreign.name, "is_active": "on"}
        self.assertEqual(self.client.post(create, data).status_code, 403)
        self.allow("categories", "create")
        self.assertEqual(self.client.post(create, dict(data, business_id=self.other.pk)).status_code, 403)
        self.assertEqual(self.client.post(create, data).status_code, 302)
        self.assertTrue(ExpenseCategory.objects.filter(business_entity=self.business, name=self.foreign.name).exists())
        self.assertEqual(self.client.get(reverse("expenses:category_edit", args=[self.local.pk])).status_code, 403)

    def test_old_cashier_links_require_reviewed_access_and_current_branch(self):
        alias = reverse("accounts:branch_records", args=["expenses"])
        create = reverse("accounts:staff_expense")
        self.assertEqual(self.client.get(alias, {"branch": self.branch.pk}).status_code, 403)
        self.allow("records")
        self.assertRedirects(self.client.get(alias, {"branch": self.branch.pk}), reverse("expenses:expense_list"))
        self.assertEqual(self.client.get(alias, {"branch": self.sibling.pk}).status_code, 403)
        self.assertEqual(self.client.get(create, {"branch": self.branch.pk}).status_code, 403)

    def test_expense_setup_does_not_grant_access(self):
        out = StringIO()
        call_command("prepare_store_expenses", stdout=out)
        self.assertIn("2 pages, 8 actions, 0 changes. No grants assigned.", out.getvalue())
        self.assertEqual(self.client.get(reverse("expenses:expense_list")).status_code, 403)
