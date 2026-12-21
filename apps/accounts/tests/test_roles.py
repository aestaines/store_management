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

    def test_fixed_roles_cannot_seed_or_edit_global_groups(self):
        from django.urls import reverse
        self.client.force_login(self.superuser)
        group = Group.objects.get(name=roles.OWNER)
        url = reverse("accounts:role_edit", args=[group.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.assertTrue(group.permissions.filter(codename="manage_users").exists())
        Group.objects.filter(name=roles.ACCOUNTANT).delete()
        page = reverse("accounts:role_list")
        self.assertEqual(self.client.post(page, {"action": "initialize"}).status_code, 403)
        self.assertFalse(Group.objects.filter(name=roles.ACCOUNTANT).exists())
        self.assertEqual(self.client.get(page).context["system_roles"],
                         ("Super Administrator", "Business Owner", "Business Administrator", "User"))
