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
        self.assertContains(response, 'name="status"')
        self.assertContains(response, "Recorded only")
        self.assertNotContains(response, self.other_record.payee)
        self.assertEqual(list(self.client.get(listing, {"status": "paid"}).context["page_obj"]), [])
        self.assertEqual(list(self.client.get(listing, {"status": "recorded_only"}).context["page_obj"]), [self.record])
        self.assertEqual(self.client.get(listing, {"status": "pending"}).status_code, 403)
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
        self.assertIn("2 pages, 9 actions, 0 changes. No grants assigned.", out.getvalue())
        self.assertEqual(self.client.get(reverse("expenses:expense_list")).status_code, 403)

    @override_settings(ERP_TREASURY_ENABLED=True)
    def test_personnel_request_and_finance_workflow_share_one_record(self):
        from decimal import Decimal
        from uuid import uuid4
        from apps.core.action_registry import TREASURY, TREASURY_ACTIONS
        from apps.treasury.models import ExpenseRequest, FundAccount, FundEntry
        self.plan.modules.add(*required_modules(TREASURY, deployment_catalog()))
        for key in ("treasury.funds", "treasury.expenses"):
            definition = BY_KEY[key]
            page, _ = RegisteredPage.objects.update_or_create(key=key, defaults={
                "module_id": TREASURY, "label": definition.label, "is_active": True})
            for name in definition.routes:
                PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
        for contract in TREASURY_ACTIONS:
            resource, _ = ModuleResource.objects.get_or_create(module_id=TREASURY, code=contract.resource,
                                                               defaults={"name": contract.resource})
            action, _ = CapabilityAction.objects.get_or_create(code=contract.action, defaults={"name": contract.action})
            ResourceCapability.objects.update_or_create(resource=resource, action=action, defaults={"is_active": True})
        listing = reverse("expenses:expense_list")
        requests = reverse("expenses:request_list")
        submit = reverse("expenses:request_submit")
        finance = reverse("treasury:expense_list")
        pay = reverse("treasury:expense_pay")
        review = reverse("treasury:expense_review")
        data = {"workspace_revision": self.revision, "key": uuid4(), "category": self.local.pk,
                "payee": "Personnel utility", "description": "January bill", "amount": "10.00"}
        # Existing Expenses page and create grants suffice; no Treasury grant is created.
        self.assertEqual(self.client.get(requests).status_code, 403)
        self.allow("records")
        self.assertContains(self.client.get(requests), "My expense requests")
        self.assertNotContains(self.client.get(requests), f'action="{submit}"')
        self.assertEqual(self.client.post(submit, data).status_code, 403)
        self.allow("records", "create")
        self.assertContains(self.client.get(listing), requests + "#submit-request")
        self.assertContains(self.client.get(reverse("stores:store_management")), requests)
        self.assertContains(self.client.get(reverse("core:help_center") + "?app=store"), "Where do I submit an expense request?")
        self.assertRedirects(self.client.get(reverse("expenses:expense_create")), requests)
        response = self.client.get(requests)
        self.assertContains(response, f'action="{submit}"')
        self.assertNotContains(response, f'action="{pay}"')
        self.assertNotContains(response, finance)
        self.assertNotContains(response, self.foreign.name)
        self.assertEqual(self.client.post(reverse("expenses:expense_create"), data).status_code, 403)
        self.assertEqual(self.client.post(submit, dict(data, workspace_revision="stale")).status_code, 403)
        self.assertEqual(self.client.post(submit, dict(data, account="1")).status_code, 403)
        self.assertRedirects(self.client.post(submit, dict(data, category=self.foreign.pk)), requests)
        self.assertFalse(ExpenseRequest.objects.exists())
        for _ in range(2):
            self.assertRedirects(self.client.post(submit, data), requests)
        row = ExpenseRequest.objects.get()
        self.assertEqual((row.store, row.requested_by, row.status), (self.branch, self.staff, "pending"))
        self.assertFalse(FundEntry.objects.exists())
        self.assertEqual(Expense.objects.count(), 2)
        self.assertEqual(self.client.get(finance).status_code, 403)
        self.assertEqual(self.client.get(reverse("treasury:index")).status_code, 403)
        self.assertEqual(self.client.post(review, {"workspace_revision": self.revision, "request_id": row.pk,
                                                 "decision": "approve"}).status_code, 403)
        self.assertEqual(self.client.post(pay, {"workspace_revision": self.revision, "request_id": row.pk}).status_code, 403)
        # Own request history is isolated even from another request at the same branch.
        other = ExpenseRequest.objects.create(key=uuid4(), store=self.branch, category=self.local,
            requested_by=self.owner, amount=8, payee="Owner private request", description="Other employee")
        ExpenseRequest.objects.create(key=uuid4(), store=self.sibling, category=self.local,
            requested_by=self.staff, amount=7, payee="Sibling private request", description="Other branch")
        self.assertContains(self.client.get(requests), "Personnel utility")
        self.assertNotContains(self.client.get(requests), other.payee)
        self.assertNotContains(self.client.get(requests), "Sibling private request")
        branch_access = self.allow("records", "view_requests_branch")
        self.assertContains(self.client.get(requests), other.payee)
        self.assertNotContains(self.client.get(requests), "Sibling private request")
        branch_access.delete()
        self.assertNotContains(self.client.get(requests), other.payee)
        # Business owner approves and pays the exact same request through Treasury.
        self.enter(self.owner)
        owner_revision = self.client.session[KEY]["revision"]
        response = self.client.get(finance)
        self.assertContains(response, row.payee)
        self.assertContains(response, requests + "#submit-request")
        self.assertNotContains(response, f'action="{reverse("treasury:expense_request")}"')
        self.assertRedirects(self.client.post(review, {"workspace_revision": owner_revision, "request_id": row.pk,
            "decision": "approve", "note": "Approved bill"}), finance)
        row.refresh_from_db()
        self.assertEqual(row.status, "approved")
        self.assertFalse(FundEntry.objects.exists())
        # Neither pending nor approved/unpaid requests enter the paid register.
        self.assertFalse(self.client.get(listing, {"status": "paid"}).context["page_obj"].object_list.exists())
        bank = FundAccount.objects.create(store=self.branch, kind="bank", name="Private funding bank")
        FundEntry.objects.create(store=self.branch, key=uuid4(), kind="opening", destination=bank, amount=50,
                                 reference="Opening balance", actor=self.owner)
        payment = {"workspace_revision": owner_revision, "key": uuid4(), "request_id": row.pk,
                   "account": bank.pk, "reference": "Paid utility receipt"}
        self.assertRedirects(self.client.post(pay, payment), finance)
        row.refresh_from_db()
        self.assertEqual(row.status, "paid")
        self.assertEqual(bank.balance, Decimal("40"))
        self.assertEqual(Expense.objects.count(), 3)
        # The requester can monitor payment without seeing finance accounts or controls.
        self.enter(self.staff)
        response = self.client.get(requests, {"status": "paid", "q": "Personnel"})
        self.assertContains(response, "Paid")
        self.assertContains(response, f"Expense #{row.expense_id}")
        self.assertNotContains(response, "Private funding bank")
        self.assertNotContains(response, other.payee)
        self.assertNotContains(response, f'action="{pay}"')
        # Expense register shows payment evidence without mixing in unpaid requests.
        register = self.client.get(listing)
        self.assertContains(register, "Status")
        self.assertContains(register, "Recorded only")
        self.assertContains(register, 'badge text-bg-success')
        self.assertEqual({item.payment_status for item in register.context["page_obj"]}, {"Recorded only", "Paid"})
        self.assertNotContains(register, other.payee)
        self.assertNotContains(register, self.other_record.payee)
        paid = self.client.get(listing, {"status": "paid", "category": self.local.pk, "q": "Personnel"})
        self.assertEqual(list(paid.context["page_obj"]), [row.expense])
        self.assertEqual(paid.context["summary"][0][1], f"{self.branch.currency_symbol}10.00")
        recorded = self.client.get(listing, {"status": "recorded_only"})
        self.assertEqual(list(recorded.context["page_obj"]), [self.record])
        self.assertEqual(recorded.context["summary"][0][1], f"{self.branch.currency_symbol}15.00")
        self.assertEqual(list(self.client.get(listing, {"status": "paid", "q": "Other petrol"}).context["page_obj"]), [])
        # Plan downgrade never permits unentitled requests; legacy register remains accessible.
        self.plan.modules.remove(TREASURY)
        self.assertEqual(self.client.get(requests).status_code, 403)
        self.assertContains(self.client.get(listing), "Add expense")
