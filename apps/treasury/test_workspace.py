"""Live authorization, navigation and write contracts for the shared module."""
from decimal import Decimal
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
from .models import FundAccount, FundEntry, FundReconciliation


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

    def grant_page(self, resource):
        JobPositionPageAccess.objects.create(position=self.position, page=self.pages["treasury." + resource],
                                             is_allowed=True)
        self.allow(resource, "view")

    def test_tabs_are_independent_and_permission_filtered(self):
        from apps.expenses.models import ExpenseCategory
        ExpenseCategory.objects.create(business_entity=self.business, name="Utilities")
        self.grant_page("funds")
        safe = FundAccount.objects.create(store=self.branch, name="Branch safe", kind="cash")
        FundAccount.objects.create(store=self.branch, name="Branch bank", kind="bank")
        FundAccount.objects.create(store=self.sibling, name="Sibling secret", kind="cash")
        post_routes = {"accounts": "account_create", "funding": "fund", "transfers": "transfer",
                       "reconciliation": "reconcile", "expenses": "expense_request"}
        overview = self.client.get(self.url)
        self.assertContains(overview, "Available in this branch")
        self.assertEqual([item["key"] for item in overview.context["tabs"]],
                         ["overview", "accounts", "reconciliation", "ledger"])
        self.assertNotContains(overview, "Sibling secret")
        self.assertIn("recent_entries", overview.context)
        for route in post_routes.values():
            self.assertNotContains(overview, f'action="{reverse("treasury:" + route)}"')
        for tab in ("accounts", "reconciliation", "ledger"):
            response = self.client.get(self.url, {"tab": tab})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["tab"], tab)
            self.assertNotContains(response, "Sibling secret")
            for route in post_routes.values():
                self.assertNotContains(response, f'action="{reverse("treasury:" + route)}"')
        for tab in ("funding", "transfers", "imports", "expenses", "unknown"):
            self.assertEqual(self.client.get(self.url, {"tab": tab}).status_code, 403)
        self.assertEqual(self.client.get(reverse("treasury:expense_list")).status_code, 403)
        self.assertEqual(self.client.get(self.url + "?tab=accounts&tab=ledger").status_code, 403)

        for action in ("create", "fund", "transfer", "reconcile", "import"):
            self.allow("funds", action)
        self.grant_page("expenses")
        self.allow("expenses", "request")
        for tab, route in post_routes.items():
            url = reverse("treasury:expense_list") if tab == "expenses" else self.url + "?tab=" + tab
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.context["tabs"]), 8)
            self.assertEqual(response.context["tab"], tab)
            self.assertContains(response, f'action="{reverse("treasury:" + route)}"')
            for other_tab, other_route in post_routes.items():
                if other_tab != tab:
                    self.assertNotContains(response, f'action="{reverse("treasury:" + other_route)}"')
            self.assertNotContains(response, "Sibling secret")
            self.assertNotIn("entries", response.context)
        imports = self.client.get(self.url, {"tab": "imports"})
        self.assertContains(imports, "Import verified POS collection")
        self.assertContains(imports, "Import matched bank deposit")
        self.assertContains(imports, "No eligible verified POS collections")
        self.assertEqual(imports.context["cash_accounts"], [safe])

    def test_expense_only_navigation_does_not_grant_funds(self):
        self.grant_page("expenses")
        self.allow("expenses", "request")
        response = self.client.get(reverse("treasury:expense_list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["key"] for item in response.context["tabs"]], ["expenses"])
        self.assertContains(response, "Submit expense request")
        self.assertNotContains(response, self.url + "?tab=accounts")
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_write_redirects_preserve_tab_and_ledger_scope(self):
        self.grant_page("funds")
        for action in ("create", "fund", "transfer", "reconcile"):
            self.allow("funds", action)
        revision = self.client.get(self.url).context["revision"]

        def submit(route, tab, **data):
            response = self.client.post(reverse("treasury:" + route), {"workspace_revision": revision, **data})
            self.assertRedirects(response, self.url + "?tab=" + tab)
            return response

        submit("account_create", "accounts", name="Main safe", kind="cash")
        safe = FundAccount.objects.get(store=self.branch, name="Main safe")
        bank = FundAccount.objects.create(store=self.branch, name="Main bank", kind="bank")
        sibling = FundAccount.objects.create(store=self.sibling, name="Other safe", kind="cash")
        submit("fund", "funding", account=safe.pk, key=uuid4(), kind="capital", amount="1000.00",
               reference="Opening capital")
        submit("fund", "funding", account=safe.pk, key=uuid4(), kind="capital", amount="0",
               reference="Rejected funding")
        submit("transfer", "transfers", source=safe.pk, destination=bank.pk, key=uuid4(),
               amount="120.00", reference="Move to bank")
        submit("reconcile", "reconciliation", account=safe.pk, actual="875.00", reference="Cash count",
               note="Investigate shortage")
        self.assertEqual(safe.balance, Decimal("880"))
        self.assertEqual(bank.balance, Decimal("120"))
        self.assertEqual(FundReconciliation.objects.get(account=safe).difference, Decimal("-5"))
        FundEntry.objects.create(key=uuid4(), store=self.sibling, destination=sibling, kind="external",
                                 amount=100, reference="Other branch private reference", actor=self.staff)
        ledger = self.client.get(self.url, {"tab": "ledger", "q": "bank", "kind": "transfer"})
        self.assertContains(ledger, "Move to bank")
        self.assertNotContains(ledger, "Opening capital")
        self.assertNotContains(ledger, "Other branch private reference")
        self.assertEqual(ledger.context["entries"].paginator.count, 1)
        FundEntry.objects.bulk_create([
            FundEntry(key=uuid4(), store=self.branch, destination=safe, kind="external",
                      amount=1, reference=f"Ledger page {i}", actor=self.staff) for i in range(51)
        ])
        response = self.client.get(self.url, {"tab": "ledger", "kind": "external", "q": "Ledger page"})
        self.assertEqual(response.context["entries"].paginator.count, 51)
        self.assertContains(response, "?tab=ledger&amp;page=2&amp;kind=external&amp;q=Ledger%20page")
        response = self.client.get(self.url, {"tab": "ledger", "kind": "external", "q": "Ledger page", "page": 2})
        self.assertEqual(len(response.context["entries"]), 1)
        self.assertEqual(self.client.get(self.url, {"page": 2}).context["tab"], "ledger")
        self.assertEqual(self.client.post(reverse("treasury:fund") + "?tab=funding",
                                         {"workspace_revision": revision}).status_code, 403)

    def test_primary_owner_can_submit_approve_and_pay_own_request(self):
        from apps.expenses.models import Expense, ExpenseCategory
        from .models import ExpenseRequest
        self.client.force_login(self.owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})
        category = ExpenseCategory.objects.create(business_entity=self.business, name="Electricity")
        url = reverse("treasury:expense_list")
        response = self.client.get(url)
        self.assertContains(response, "As the primary business owner")
        revision = response.context["revision"]

        def submit(route, **data):
            return self.client.post(reverse("treasury:" + route), {"workspace_revision": revision, **data})

        self.assertRedirects(submit("expense_request", key=uuid4(), category=category.pk, amount="5000",
                                    payee="Utility", description="January electricity"), url)
        row = ExpenseRequest.objects.get()
        response = self.client.get(url)
        self.assertContains(response, "Approve my request")
        self.assertRedirects(submit("expense_review", request_id=row.pk, decision="approve", note="Checked statement"), url)
        row.refresh_from_db()
        self.assertTrue(row.owner_self_approved)
        self.assertEqual(row.status, "approved")
        self.assertFalse(Expense.objects.exists())
        self.assertContains(self.client.get(url), "No individual active treasury account has sufficient funds")
        self.assertRedirects(submit("account_create", name="Business bank", kind="bank"), self.url + "?tab=accounts")
        bank = FundAccount.objects.get(store=self.branch, name="Business bank")
        self.assertRedirects(submit("fund", key=uuid4(), account=bank.pk, kind="opening", amount="30000",
                                    reference="Opening statement"), self.url + "?tab=funding")
        response = self.client.get(url, {"status": "approved", "q": "Electricity"})
        self.assertContains(response, "Business bank")
        self.assertContains(response, "30,000.00")
        self.assertRedirects(submit("expense_pay", request_id=row.pk, account=bank.pk, key=uuid4(),
                                    reference="Receipt 001"), url)
        row.refresh_from_db()
        self.assertEqual(row.status, "paid")
        self.assertEqual(bank.balance, Decimal("25000"))
        self.assertEqual(Expense.objects.get().funding_source, "Business bank")
        self.assertContains(self.client.get(url, {"status": "paid"}), "Owner self-approved")

    def test_staff_cannot_self_approve_even_with_approval_capability(self):
        from apps.expenses.models import ExpenseCategory
        from .models import ExpenseRequest
        self.grant_page("expenses")
        self.allow("expenses", "request")
        self.allow("expenses", "approve")
        category = ExpenseCategory.objects.create(business_entity=self.business, name="Water")
        url = reverse("treasury:expense_list")
        revision = self.client.get(url).context["revision"]
        self.client.post(reverse("treasury:expense_request"), {"workspace_revision": revision, "key": uuid4(),
            "category": category.pk, "amount": "300", "payee": "Water provider", "description": "January water"})
        row = ExpenseRequest.objects.get()
        response = self.client.get(url)
        self.assertContains(response, "Awaiting an independent approver")
        self.assertNotContains(response, "Approve my request")
        self.client.post(reverse("treasury:expense_review"), {"workspace_revision": revision,
                         "request_id": row.pk, "decision": "approve"})
        row.refresh_from_db()
        self.assertEqual(row.status, "pending")
        self.assertFalse(row.owner_self_approved)
