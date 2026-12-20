from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase

from apps.accounts import roles
from apps.core.testing import RoleTestCase


class SeedRolesTests(TestCase):
    def test_creates_all_roles_and_is_idempotent(self):
        call_command("seed_roles", verbosity=0)
        call_command("seed_roles", verbosity=0)
        self.assertEqual(Group.objects.filter(name__in=roles.ROLE_NAMES).count(), 7)
        cashier = Group.objects.get(name=roles.CASHIER)
        self.assertEqual(cashier.permissions.count(), len(roles.ROLE_PERMISSIONS[roles.CASHIER]))

    def test_customised_roles_are_kept_unless_reset(self):
        call_command("seed_roles", verbosity=0)
        manager = Group.objects.get(name=roles.MANAGER)
        manager.permissions.remove(manager.permissions.get(codename="view_reports"))
        call_command("seed_roles", verbosity=0)
        self.assertFalse(manager.permissions.filter(codename="view_reports").exists())
        call_command("seed_roles", "--reset", verbosity=0)
        self.assertTrue(manager.permissions.filter(codename="view_reports").exists())


class RolePermissionTests(RoleTestCase):
    def test_cashier_cannot_touch_costs_users_or_financials(self):
        for code in ("use_pos", "view_dashboard", "manage_customers"):
            self.assertTrue(self.cashier.has_perm(f"accounts.{code}"), code)
        for code in ("view_cost_price", "manage_users", "view_audit_logs",
                     "view_financial_reports", "manage_inventory", "manage_settings"):
            self.assertFalse(self.cashier.has_perm(f"accounts.{code}"), code)

    def test_accountant_sees_financial_reports_but_cannot_sell(self):
        self.assertTrue(self.accountant.has_perm("accounts.view_financial_reports"))
        self.assertFalse(self.accountant.has_perm("accounts.use_pos"))

    def test_owner_and_superuser_have_everything(self):
        for code in roles.ALL_CODENAMES:
            self.assertTrue(self.owner.has_perm(f"accounts.{code}"), code)
            self.assertTrue(self.superuser.has_perm(f"accounts.{code}"), code)

    def test_role_name_property(self):
        self.assertEqual(self.owner.role_name, roles.OWNER)
        self.assertEqual(self.superuser.role_name, roles.SUPER_ADMIN)
        self.assertEqual(self.accountant.role_name, roles.ACCOUNTANT)


    def test_permission_sections_cover_each_declared_permission_once(self):
        grouped = [code for section in roles.PERMISSION_SECTIONS.values() for code in section]
        self.assertCountEqual(grouped, roles.ALL_CODENAMES)

    def test_owner_editor_keeps_user_management_required(self):
        from django.urls import reverse

        self.client.force_login(self.superuser)
        group = Group.objects.get(name=roles.OWNER)
        url = reverse("accounts:role_edit", args=[group.pk])
        response = self.client.get(url)
        self.assertContains(response, 'role="switch"', count=len(roles.ALL_CODENAMES))
        self.assertContains(response, "Point of sale (POS)")
        self.assertContains(response, "(Required)")
        selected = group.permissions.get(codename="use_pos")
        self.assertContains(self.client.post(url, {"permissions": [selected.pk]}), "must keep")
        self.assertTrue(group.permissions.filter(codename="manage_users").exists())


    def test_missing_roles_are_listed_and_initialized_without_reset(self):
        from django.urls import reverse

        self.client.force_login(self.superuser)
        Group.objects.filter(name=roles.ACCOUNTANT).delete()
        cashier = Group.objects.get(name=roles.CASHIER)
        cashier.permissions.clear()
        url = reverse("accounts:role_list")
        page = self.client.get(url)
        self.assertContains(page, roles.ACCOUNTANT)
        self.assertContains(page, "Not initialized")
        self.assertFalse(Group.objects.filter(name=roles.ACCOUNTANT).exists())
        self.assertRedirects(self.client.post(url, {"action": "initialize"}), url)
        self.assertTrue(Group.objects.get(name=roles.ACCOUNTANT).permissions.exists())
        self.assertFalse(cashier.permissions.exists())
