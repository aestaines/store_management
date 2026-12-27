"""The legacy expense permission must not bypass the selected workspace."""
from datetime import date

from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.expenses.models import Expense, ExpenseCategory
from apps.stores.business_workspace_session import KEY

from . import test_inventory_overview_pilot as fixtures
from .entitlements import deployment_catalog, required_modules


@override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
class ExpenseWorkspaceTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules("aes.retail.expenses", deployment_catalog()))
        permission = Permission.objects.get(content_type__app_label="accounts", codename="manage_expenses")
        self.owner.user_permissions.add(permission)
        self.client.force_login(self.owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.sibling.pk})
        self.revision = self.client.session[KEY]["revision"]
        self.category = ExpenseCategory.objects.create(name="Local freight")
        self.foreign = ExpenseCategory.objects.create(name="Foreign vendor category")
        self.selected = Expense.objects.create(store=self.sibling, category=self.category, payee="Second counter", amount=10)
        self.primary = Expense.objects.create(store=self.branch, category=self.category, payee="Primary counter", amount=20)
        Expense.objects.create(store=self.other_branch, category=self.foreign, payee="Other business", amount=30)
        self.listing = reverse("expenses:expense_list")

    def test_list_and_documents_follow_selected_branch(self):
        response = self.client.get(self.listing)
        self.assertContains(response, self.selected.payee)
        self.assertNotContains(response, self.primary.payee)
        self.assertNotContains(response, self.foreign.name)
        self.assertNotContains(response, "Other business")
        self.assertEqual(self.client.get(self.listing, {"category": self.foreign.pk}).status_code, 403)
        self.assertContains(response, self.revision)
        for route in ("expense_edit", "expense_receipt"):
            self.assertEqual(self.client.get(reverse("expenses:" + route, args=[self.primary.pk])).status_code, 404)
        url = reverse("expenses:expense_delete", args=[self.primary.pk])
        self.assertEqual(self.client.post(url, {"workspace_revision": self.revision}).status_code, 404)
        self.assertEqual(Expense.objects.count(), 3)

    def test_workspace_form_and_stale_write(self):
        url = reverse("expenses:expense_create")
        response = self.client.get(url)
        self.assertContains(response, self.revision)
        self.assertNotContains(response, self.foreign.name)
        data = {"store": self.sibling.pk, "category": self.category.pk, "amount": "5.00",
                "payee": "Local only", "expense_date": date.today(), "workspace_revision": self.revision}
        self.assertEqual(self.client.post(url, dict(data, store=self.branch.pk)).status_code, 403)
        self.assertEqual(self.client.post(url, dict(data, category=self.foreign.pk)).status_code, 200)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(Expense.objects.get(payee="Local only").store_id, self.sibling.pk)
        self.client.post(self.switch, {"branch": self.branch.pk})
        self.assertEqual(self.client.post(url, dict(data, store=self.branch.pk)).status_code, 403)
        self.client.post(self.switch, {"branch": ""})
        self.assertEqual(self.client.get(self.listing).status_code, 403)

    def test_shared_definitions_read_only_and_plan_rechecked(self):
        self.assertEqual(self.client.get(reverse("expenses:category_edit", args=[self.category.pk])).status_code, 403)
        self.plan.modules.remove("aes.retail.expenses")
        self.assertEqual(self.client.get(self.listing).status_code, 403)

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=False)
    def test_primary_only_cashier_dashboard_never_renders_under_sibling_header(self):
        from django.core.exceptions import PermissionDenied
        from django.test import RequestFactory
        from apps.dashboard.views import index
        from apps.stores.business_workspace_session import select_workspace

        request = RequestFactory().get(reverse("dashboard:index"))
        request.user = self.staff
        request.session = {}
        request.operational_access = {"view_dashboard"}
        from django.urls import resolve
        request.resolver_match = resolve(request.path)
        select_workspace(self.staff, request.session, business_id=self.business.pk, branch_id=self.sibling.pk)
        with self.assertRaises(PermissionDenied):
            index(request)
