from django.core import mail
from django.test import Client, override_settings
from django.urls import reverse

from apps.accounts.models import LoginHistory, UserSession
from apps.audit_logs.models import AuditLog
from apps.core.testing import RoleTestCase


class LoginLogoutTests(RoleTestCase):
    def login_url(self):
        return reverse("accounts:login")

    def test_successful_login_records_history_session_and_audit(self):
        resp = self.client.post(self.login_url(), {"username": "cashier", "password": self.password})
        self.assertRedirects(resp, reverse("dashboard:index"), fetch_redirect_response=False)
        self.assertTrue(LoginHistory.objects.filter(user=self.cashier, event="login").exists())
        self.assertEqual(UserSession.objects.filter(user=self.cashier).count(), 1)
        self.assertTrue(AuditLog.objects.filter(action="login", user=self.cashier).exists())

    def test_failed_login_is_recorded(self):
        resp = self.client.post(self.login_url(), {"username": "cashier", "password": "wrong"})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(LoginHistory.objects.filter(username="cashier", event="failed").exists())
        self.assertTrue(AuditLog.objects.filter(action="login_failed", username="cashier").exists())

    def test_inactive_user_cannot_log_in(self):
        self.cashier.__class__.objects.filter(pk=self.cashier.pk).update(is_active=False)
        resp = self.client.post(self.login_url(), {"username": "cashier", "password": self.password})
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout_requires_post_and_clears_tracked_session(self):
        self.client.post(self.login_url(), {"username": "cashier", "password": self.password})
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)
        resp = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(resp, reverse("home"), fetch_redirect_response=False)
        self.assertTrue(LoginHistory.objects.filter(user=self.cashier, event="logout").exists())
        self.assertEqual(UserSession.objects.filter(user=self.cashier).count(), 0)

    def test_anonymous_users_are_sent_to_login(self):
        for name in ("dashboard:index", "accounts:user_list", "audit_logs:list", "stores:settings",
                     "accounts:profile"):
            resp = self.client.get(reverse(name))
            self.assertEqual(resp.status_code, 302, name)
            self.assertIn(self.login_url(), resp["Location"])


class AccessMatrixTests(RoleTestCase):
    def status_for(self, user, url_name):
        self.client.force_login(user)
        return self.client.get(reverse(url_name)).status_code

    def test_pages_are_limited_by_role(self):
        matrix = {
            "dashboard:index": dict(owner=200, manager=200, cashier=200, inventory=200, purchasing=200, accountant=200),
            "accounts:user_list": dict(superuser=200, owner=403, manager=403, cashier=403, inventory=403, purchasing=403, accountant=403),
            "accounts:login_history": dict(superuser=200, owner=403, manager=403, cashier=403, inventory=403, purchasing=403, accountant=403),
            "accounts:role_list": dict(superuser=200, owner=403, manager=403, cashier=403, inventory=403, purchasing=403, accountant=403),
            "accounts:user_create": dict(superuser=200, owner=403, manager=403, cashier=403, inventory=403, purchasing=403, accountant=403),
            "audit_logs:list": dict(owner=200, manager=403, cashier=403, inventory=403, purchasing=403, accountant=403),
            "stores:settings": dict(owner=200, manager=403, cashier=403, inventory=403, purchasing=403, accountant=403),
        }
        for url_name, expected in matrix.items():
            for username, status in expected.items():
                self.assertEqual(self.status_for(getattr(self, username), url_name), status,
                                 f"{username} -> {url_name}")

    def test_sidebar_only_shows_permitted_modules(self):
        self.client.force_login(self.cashier)
        cashier_page = self.client.get(reverse("dashboard:index"))
        for name in ("audit_logs:list", "accounts:user_list", "stores:settings", "accounts:role_list"):
            self.assertNotContains(cashier_page, reverse(name))
        self.client.force_login(self.owner)
        owner_page = self.client.get(reverse("dashboard:index"))
        for name in ("audit_logs:list", "stores:settings"):
            self.assertContains(owner_page, reverse(name))
        self.client.force_login(self.superuser)
        platform_page = self.client.get(reverse("dashboard:index"))
        for name in ("accounts:user_list", "accounts:role_list", "accounts:login_history"):
            self.assertNotContains(owner_page, reverse(name))
            self.assertContains(platform_page, reverse(name))

    def test_403_page_is_friendly(self):
        self.client.force_login(self.cashier)
        resp = self.client.get(reverse("accounts:user_list"))
        self.assertContains(resp, "Access Denied", status_code=403)

    def test_404_page_renders_for_anonymous_and_signed_in(self):
        self.assertEqual(self.client.get("/does-not-exist/").status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get("/does-not-exist/").status_code, 404)


class ProfileAndPasswordTests(RoleTestCase):
    def test_profile_update(self):
        self.client.force_login(self.cashier)
        resp = self.client.post(reverse("accounts:profile"), {
            "first_name": "Maria", "last_name": "Santos", "email": "maria@example.com", "phone": "0917"})
        self.assertRedirects(resp, reverse("accounts:profile"))
        self.cashier.refresh_from_db()
        self.assertEqual(self.cashier.first_name, "Maria")
        self.assertTrue(AuditLog.objects.filter(module="accounts", action="update", user=self.cashier).exists())

    def test_profile_rejects_duplicate_email_case_insensitively(self):
        self.client.force_login(self.cashier)
        resp = self.client.post(reverse("accounts:profile"), {
            "first_name": "A", "last_name": "B", "email": "OWNER@example.com", "phone": ""})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "already uses this email")

    def test_password_change_keeps_this_session_and_ends_others(self):
        other = Client()
        other.post(reverse("accounts:login"), {"username": "cashier", "password": self.password})
        mine = Client()
        mine.post(reverse("accounts:login"), {"username": "cashier", "password": self.password})
        resp = mine.post(reverse("accounts:password_change"), {
            "old_password": self.password, "new_password1": "An0ther-Str0ng-Pass", "new_password2": "An0ther-Str0ng-Pass"})
        self.assertRedirects(resp, reverse("accounts:profile"))
        self.cashier.refresh_from_db()
        self.assertTrue(self.cashier.check_password("An0ther-Str0ng-Pass"))
        self.assertEqual(mine.get(reverse("accounts:profile")).status_code, 200)
        self.assertEqual(other.get(reverse("accounts:profile")).status_code, 302)
        self.assertEqual(UserSession.objects.filter(user=self.cashier).count(), 1)
        self.assertTrue(AuditLog.objects.filter(action="password_change", user=self.cashier).exists())

    def test_password_change_rejects_wrong_old_password(self):
        self.client.force_login(self.cashier)
        resp = self.client.post(reverse("accounts:password_change"), {
            "old_password": "nope", "new_password1": "An0ther-Str0ng-Pass", "new_password2": "An0ther-Str0ng-Pass"})
        self.assertEqual(resp.status_code, 200)
        self.cashier.refresh_from_db()
        self.assertTrue(self.cashier.check_password(self.password))


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PasswordResetTests(RoleTestCase):
    def test_reset_email_flow(self):
        resp = self.client.post(reverse("accounts:password_reset"), {"email": "cashier@example.com"})
        self.assertRedirects(resp, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/accounts/reset/", mail.outbox[0].body)

        import re
        path = re.search(r"https?://[^/\s]+(/accounts/reset/\S+)", mail.outbox[0].body).group(1)
        html, mimetype = mail.outbox[0].alternatives[0]
        self.assertEqual(mimetype, "text/html")
        self.assertIn("AESBizNiz Technologies", html)
        self.assertIn("Reset My Password", html)
        self.assertIn(path, html)
        resp = self.client.get(path, follow=True)
        final_url = resp.redirect_chain[-1][0]
        resp = self.client.post(final_url, {"new_password1": "Br4nd-New-Passw0rd", "new_password2": "Br4nd-New-Passw0rd"})
        self.assertRedirects(resp, reverse("accounts:password_reset_complete"))
        self.cashier.refresh_from_db()
        self.assertTrue(self.cashier.check_password("Br4nd-New-Passw0rd"))
        self.assertTrue(AuditLog.objects.filter(action="password_change", user=self.cashier).exists())

    def test_unknown_email_gives_same_response_and_sends_nothing(self):
        resp = self.client.post(reverse("accounts:password_reset"), {"email": "nobody@example.com"})
        self.assertRedirects(resp, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)
