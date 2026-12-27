"""The legacy expense permission must not bypass the selected workspace."""
from datetime import date

from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.expenses.models import Expense, ExpenseCategory
from apps.stores.business_workspace_session import KEY

from . import test_inventory_overview_pilot as fixtures
from .entitlements import deployment_catalog, required_modules


@override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, ERP_STORE_EXPENSES_ENABLED=False, OTP_LOGIN_INTEGRATION_ENABLED=False)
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
        self.category = ExpenseCategory.objects.create(name="Local freight", business_entity=self.business)
        self.foreign = ExpenseCategory.objects.create(name="Foreign vendor category", business_entity=self.other)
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

    def test_foreign_definition_denied_and_plan_rechecked(self):
        self.assertEqual(self.client.get(reverse("expenses:category_edit", args=[self.foreign.pk])).status_code, 404)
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

    def test_category_follows_business_across_branches_and_stale_forms_fail(self):
        url = reverse("expenses:category_create")
        data = {"workspace_revision": self.revision, "name": self.foreign.name, "is_active": "on"}
        self.assertContains(self.client.get(url), self.revision)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        local = ExpenseCategory.objects.get(business_entity=self.business, name=self.foreign.name)
        self.assertNotEqual(local.pk, self.foreign.pk)
        duplicate = self.client.post(url, dict(data, name=" " + self.foreign.name.upper() + " "))
        self.assertIn("name", duplicate.context["form"].errors)
        self.client.post(self.switch, {"branch": self.branch.pk})
        edit = reverse("expenses:category_edit", args=[local.pk])
        self.assertContains(self.client.get(edit), local.name)
        self.assertEqual(self.client.post(edit, data).status_code, 403)
        data.update(workspace_revision=self.client.session[KEY]["revision"], name="Updated freight")
        self.assertEqual(self.client.post(edit, data).status_code, 302)
        self.assertContains(self.client.get(reverse("expenses:category_list")), "Updated freight")
        self.assertTrue(ExpenseCategory.objects.filter(pk=self.foreign.pk, name=self.foreign.name).exists())

    def test_used_category_cannot_be_deactivated(self):
        edit = reverse("expenses:category_edit", args=[self.category.pk])
        response = self.client.post(edit, {"workspace_revision": self.revision, "name": self.category.name})
        self.assertIn("is_active", response.context["form"].errors)
        self.category.refresh_from_db()
        self.assertTrue(self.category.is_active)

    def test_migration_splits_shared_history_without_copying_unused_custom_labels(self):
        from importlib import import_module
        from types import SimpleNamespace
        from django.apps import apps
        from django.db import connection

        split = import_module("apps.expenses.migrations.0003_split_shared_categories").split_categories
        shared = ExpenseCategory.objects.create(name="Shared freight", is_active=False)
        ExpenseCategory.objects.create(name="Unknown label")
        ExpenseCategory.objects.create(name="Water")
        rows = [Expense.objects.create(category=shared, store=branch, amount=17)
                for branch in (self.branch, self.sibling, self.other_branch)]
        for _ in range(2):
            split(apps, SimpleNamespace(connection=connection))
        for row in rows:
            row.refresh_from_db()
            self.assertEqual(row.category.business_entity_id, row.store.business_entity_id)
            self.assertFalse(row.category.is_active)
            self.assertEqual(row.amount, 17)
        self.assertEqual(rows[0].category_id, rows[1].category_id)
        self.assertNotEqual(rows[0].category_id, rows[2].category_id)
        self.assertFalse(ExpenseCategory.objects.filter(name="Unknown label", business_entity__isnull=False).exists())
        self.assertTrue(ExpenseCategory.objects.filter(business_entity=self.other, name="Water").exists())

    def test_standard_categories_seed_only_target_business(self):
        from django.core.management import call_command
        for _ in range(2):
            call_command("seed_expense_categories", business=self.business.code)
        self.assertEqual(ExpenseCategory.objects.filter(business_entity=self.business, name="Rent").count(), 1)
        self.assertFalse(ExpenseCategory.objects.filter(business_entity=self.other, name="Rent").exists())
