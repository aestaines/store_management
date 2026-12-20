from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client
from django.urls import reverse

from apps.accounts import roles
from apps.accounts.models import UserSession
from apps.audit_logs.models import AuditLog
from apps.core.testing import RoleTestCase

User = get_user_model()
GOOD_PASSWORD = "Tr0ub4dor&3xyz"


def user_data(**overrides):
    data = {
        "username": "newbie", "first_name": "New", "last_name": "Bie", "email": "Newbie@Example.com",
        "phone": "0917", "store": "", "role": roles.CASHIER, "is_active": "on",
        "password1": GOOD_PASSWORD, "password2": GOOD_PASSWORD,
    }
    data.update(overrides)
    return data


class UserManagementTests(RoleTestCase):
    def test_platform_creates_user_with_role_and_audit_entry(self):
        self.client.force_login(self.superuser)
        resp = self.client.post(reverse("accounts:user_create"), user_data(role=roles.BUSINESS_OWNER))
        self.assertRedirects(resp, reverse("accounts:user_list"))
        user = User.objects.get(username="newbie")
        self.assertEqual(user.email, "newbie@example.com")
        self.assertEqual(user.role_name, roles.BUSINESS_OWNER)
        self.assertTrue(user.check_password(GOOD_PASSWORD))
        self.assertFalse(user.is_superuser)
        self.assertTrue(AuditLog.objects.filter(action="create", module="accounts", record_id=str(user.pk)).exists())

    def test_new_user_needs_a_password(self):
        self.client.force_login(self.superuser)
        resp = self.client.post(reverse("accounts:user_create"), user_data(password1="", password2=""))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.filter(username="newbie").exists())

    def test_weak_or_mismatched_passwords_are_rejected(self):
        self.client.force_login(self.superuser)
        self.client.post(reverse("accounts:user_create"), user_data(password1="12345678", password2="12345678"))
        self.client.post(reverse("accounts:user_create"), user_data(password2="Different-Passw0rd!"))
        self.assertFalse(User.objects.filter(username="newbie").exists())

    def test_duplicate_email_is_rejected_ignoring_case(self):
        self.client.force_login(self.superuser)
        resp = self.client.post(reverse("accounts:user_create"), user_data(email="OWNER@example.com"))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.filter(username="newbie").exists())

    def test_owner_cannot_create_super_administrator(self):
        self.client.force_login(self.owner)
        resp = self.client.post(reverse("accounts:user_create"), user_data(role=roles.SUPER_ADMIN))
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(User.objects.filter(username="newbie").exists())

    def test_owner_cannot_create_another_owner(self):
        self.client.force_login(self.owner)
        resp = self.client.post(reverse("accounts:user_create"), user_data(role=roles.OWNER))
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(User.objects.filter(username="newbie").exists())

    def test_superuser_can_create_super_administrator(self):
        self.client.force_login(self.superuser)
        self.client.post(reverse("accounts:user_create"), user_data(role=roles.SUPER_ADMIN))
        user = User.objects.get(username="newbie")
        self.assertTrue(user.is_superuser and user.is_staff)

    def test_cashier_and_manager_cannot_create_users(self):
        for user in (self.cashier, self.manager):
            self.client.force_login(user)
            resp = self.client.post(reverse("accounts:user_create"), user_data())
            self.assertEqual(resp.status_code, 403)
        self.assertFalse(User.objects.filter(username="newbie").exists())

    def test_edit_user_changes_role_and_logs_permission_change(self):
        self.client.force_login(self.superuser)
        data = user_data(username="manager", email="manager@example.com", role=roles.INVENTORY,
                         password1="", password2="", phone="0999")
        resp = self.client.post(reverse("accounts:user_edit", args=[self.manager.pk]), data)
        self.assertRedirects(resp, reverse("accounts:user_list"))
        manager = User.objects.get(pk=self.manager.pk)
        self.assertEqual(manager.role_name, roles.INVENTORY)
        self.assertEqual(manager.groups.count(), 1)
        self.assertTrue(AuditLog.objects.filter(action="permission_change", record_id=str(manager.pk)).exists())
        update = AuditLog.objects.filter(action="update", record_id=str(manager.pk)).first()
        self.assertEqual(update.new_values["phone"], "0999")

    def test_owner_cannot_edit_a_super_administrator(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("accounts:user_edit", args=[self.superuser.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("accounts:user_toggle", args=[self.superuser.pk])).status_code, 403)

    def test_cannot_change_own_role_or_deactivate_self(self):
        self.client.force_login(self.owner)
        data = user_data(username="owner", email="owner@example.com", role=roles.MANAGER, password1="", password2="")
        resp = self.client.post(reverse("accounts:user_edit", args=[self.owner.pk]), data)
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(User.objects.get(pk=self.owner.pk).role_name, roles.OWNER)
        self.assertEqual(self.client.post(reverse("accounts:user_toggle", args=[self.owner.pk])).status_code, 403)
        self.assertTrue(User.objects.get(pk=self.owner.pk).is_active)

    def test_toggle_requires_post(self):
        self.client.force_login(self.superuser)
        self.assertEqual(self.client.get(reverse("accounts:user_toggle", args=[self.cashier.pk])).status_code, 405)

    def test_deactivating_a_user_signs_them_out_and_blocks_login(self):
        victim = Client()
        victim.post(reverse("accounts:login"), {"username": "cashier", "password": self.password})
        self.assertEqual(victim.get(reverse("dashboard:index")).status_code, 200)
        self.client.force_login(self.superuser)
        self.client.post(reverse("accounts:user_toggle", args=[self.cashier.pk]))
        self.assertFalse(User.objects.get(pk=self.cashier.pk).is_active)
        self.assertEqual(victim.get(reverse("dashboard:index")).status_code, 302)
        self.assertEqual(UserSession.objects.filter(user=self.cashier).count(), 0)
        self.assertTrue(AuditLog.objects.filter(module="accounts", message__contains="deactivated").exists())
        self.client.post(reverse("accounts:user_toggle", args=[self.cashier.pk]))
        self.assertTrue(User.objects.get(pk=self.cashier.pk).is_active)

    def test_admin_password_reset_signs_user_out(self):
        victim = Client()
        victim.post(reverse("accounts:login"), {"username": "cashier", "password": self.password})
        self.client.force_login(self.superuser)
        data = user_data(username="cashier", email="cashier@example.com", password1="N3w-Admin-Set-Pass", password2="N3w-Admin-Set-Pass")
        self.client.post(reverse("accounts:user_edit", args=[self.cashier.pk]), data)
        self.assertTrue(User.objects.get(pk=self.cashier.pk).check_password("N3w-Admin-Set-Pass"))
        self.assertEqual(victim.get(reverse("dashboard:index")).status_code, 302)
        entry = AuditLog.objects.filter(action="update", record_id=str(self.cashier.pk)).first()
        self.assertIn("password", entry.new_values)

    def test_list_search_and_filters(self):
        self.client.force_login(self.superuser)
        resp = self.client.get(reverse("accounts:user_list"), {"role": roles.CASHIER})
        self.assertEqual([u.username for u in resp.context["page_obj"]], ["cashier"])
        resp = self.client.get(reverse("accounts:user_list"), {"role": roles.SUPER_ADMIN})
        self.assertEqual([u.username for u in resp.context["page_obj"]], ["root_admin"])
        resp = self.client.get(reverse("accounts:user_list"), {"q": "account"})
        self.assertEqual([u.username for u in resp.context["page_obj"]], ["accountant"])
        User.objects.filter(pk=self.cashier.pk).update(is_active=False)
        resp = self.client.get(reverse("accounts:user_list"), {"status": "inactive"})
        self.assertEqual([u.username for u in resp.context["page_obj"]], ["cashier"])

    def test_login_history_page_and_filter(self):
        Client().post(reverse("accounts:login"), {"username": "ghost", "password": "x"})
        self.client.force_login(self.superuser)
        resp = self.client.get(reverse("accounts:login_history"), {"event": "failed"})
        self.assertEqual([h.username for h in resp.context["page_obj"]], ["ghost"])


class RoleEditingTests(RoleTestCase):
    def module_perms(self):
        return Permission.objects.filter(content_type__app_label="accounts", content_type__model="access")

    def test_platform_can_change_role_permissions_and_it_is_audited(self):
        from django.contrib.auth.models import Group
        group = Group.objects.get(name=roles.MANAGER)
        self.client.force_login(self.superuser)
        keep = self.module_perms().exclude(codename="view_reports")
        resp = self.client.post(reverse("accounts:role_edit", args=[group.pk]), {"permissions": [p.pk for p in keep]})
        self.assertRedirects(resp, reverse("accounts:role_list"))
        self.assertFalse(group.permissions.filter(codename="view_reports").exists())
        self.assertTrue(group.permissions.filter(codename="manage_users").exists())
        entry = AuditLog.objects.get(action="permission_change", record_id=str(group.pk))
        self.assertNotIn("view_reports", entry.new_values["permissions"])
        self.assertIn("view_reports", entry.old_values["permissions"])

    def test_owner_role_must_keep_manage_users(self):
        from django.contrib.auth.models import Group
        group = Group.objects.get(name=roles.OWNER)
        self.client.force_login(self.superuser)
        keep = self.module_perms().exclude(codename="manage_users")
        resp = self.client.post(reverse("accounts:role_edit", args=[group.pk]), {"permissions": [p.pk for p in keep]})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(group.permissions.filter(codename="manage_users").exists())

    def test_super_administrator_role_is_not_editable(self):
        from django.contrib.auth.models import Group
        group = Group.objects.get(name=roles.SUPER_ADMIN)
        self.client.force_login(self.superuser)
        resp = self.client.get(reverse("accounts:role_edit", args=[group.pk]))
        self.assertRedirects(resp, reverse("accounts:role_list"))

    def test_manager_cannot_edit_roles(self):
        from django.contrib.auth.models import Group
        group = Group.objects.get(name=roles.CASHIER)
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse("accounts:role_edit", args=[group.pk])).status_code, 403)

    def test_role_list_shows_counts(self):
        self.client.force_login(self.superuser)
        resp = self.client.get(reverse("accounts:role_list"))
        by_name = {g.name: g for g in resp.context["groups"]}
        self.assertEqual(by_name[roles.CASHIER].user_count, 1)
        self.assertEqual(len(resp.context["groups"]), 7)


class PlatformBoundaryTests(RoleTestCase):
    def test_owner_cannot_access_global_account_endpoints(self):
        from django.contrib.auth.models import Group
        self.client.force_login(self.owner)
        group = Group.objects.get(name=roles.MANAGER)
        for name, args in [("user_list", []), ("user_create", []), ("user_edit", [self.cashier.pk]), ("role_list", []), ("role_edit", [group.pk]), ("login_history", [])]:
            with self.subTest(name=name):
                url = reverse("accounts:" + name, args=args)
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.assertEqual(self.client.post(reverse("accounts:user_toggle", args=[self.cashier.pk])).status_code, 403)
        self.cashier.refresh_from_db()
        self.assertTrue(self.cashier.is_active)

    def test_platform_navigation_hidden_from_owner(self):
        from apps.core.navigation import build_navigation
        urls = {reverse("accounts:" + name) for name in ("user_list", "role_list", "login_history")}
        self.assertFalse(urls & {item.get("href") for item in build_navigation(self.owner, "")})
        self.assertTrue(urls <= {item.get("href") for item in build_navigation(self.superuser, "")})
