"""Regression tests for administrative credential management."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserSession
from apps.audit_logs.models import AuditLog


User = get_user_model()


@override_settings(
    OTP_LOGIN_INTEGRATION_ENABLED=False,
    OTP_TEST_BYPASS=False,
)
class AdminPasswordSecurityTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="security-admin",
            email="security-admin@example.test",
            password="Admin-example!482",
        )
        self.target = User.objects.create_user(
            username="security-target",
            email="security-target@example.test",
            password="Target-example!482",
        )
        self.other = User.objects.create_user(
            username="security-other",
            email="security-other@example.test",
            password="Other-example!482",
        )

        self.client.force_login(self.admin)

        self.target_client = Client()
        self.target_client.force_login(self.target)

        self.second_client = Client()
        self.second_client.force_login(self.target)

        self.other_client = Client()
        self.other_client.force_login(self.other)

        self.url = reverse(
            "admin:auth_user_password_change",
            args=[self.target.pk],
        )

        self.password = "Replacement-example!963"

    def payload(self):
        return {
            "usable_password": "true",
            "password1": self.password,
            "password2": self.password,
        }

    def test_admin_can_change_target_password(self):
        response = self.client.post(self.url, self.payload())
        self.assertEqual(response.status_code, 302)

        self.target.refresh_from_db()
        self.assertTrue(self.target.check_password(self.password))
        self.assertFalse(
            self.target.check_password("Target-example!482")
        )

    def test_admin_reset_revokes_all_target_sessions(self):
        keys = [
            self.target_client.session.session_key,
            self.second_client.session.session_key,
        ]

        self.assertEqual(
            UserSession.objects.filter(user=self.target).count(),
            2,
        )

        response = self.client.post(self.url, self.payload())
        self.assertEqual(response.status_code, 302)

        self.assertFalse(
            UserSession.objects.filter(user=self.target).exists()
        )
        self.assertFalse(
            Session.objects.filter(session_key__in=keys).exists()
        )

    def test_admin_reset_preserves_unrelated_sessions(self):
        admin_key = self.client.session.session_key
        other_key = self.other_client.session.session_key

        response = self.client.post(self.url, self.payload())
        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            UserSession.objects.filter(
                user=self.admin,
                session_key=admin_key,
            ).exists()
        )
        self.assertTrue(
            UserSession.objects.filter(
                user=self.other,
                session_key=other_key,
            ).exists()
        )

        self.assertEqual(
            self.client.session.get("_auth_user_id"),
            str(self.admin.pk),
        )
        self.assertEqual(
            self.other_client.session.get("_auth_user_id"),
            str(self.other.pk),
        )

    def test_invalid_password_preserves_target_sessions(self):
        payload = self.payload()
        payload["password2"] = "Different-example!963"

        response = self.client.post(self.url, payload)
        self.assertEqual(response.status_code, 200)

        self.target.refresh_from_db()
        self.assertTrue(
            self.target.check_password("Target-example!482")
        )
        self.assertEqual(
            UserSession.objects.filter(user=self.target).count(),
            2,
        )

    def test_admin_self_reset_redirects_to_erp_password_change(self):
        url = reverse(
            "admin:auth_user_password_change",
            args=[self.admin.pk],
        )

        response = self.client.get(url)
        self.assertRedirects(
            response,
            reverse("accounts:password_change"),
            fetch_redirect_response=False,
        )

        response = self.client.post(url, self.payload())
        self.assertRedirects(
            response,
            reverse("accounts:password_change"),
            fetch_redirect_response=False,
        )

        self.admin.refresh_from_db()
        self.assertTrue(
            self.admin.check_password("Admin-example!482")
        )

    def test_admin_reset_records_audit_event(self):
        response = self.client.post(self.url, self.payload())
        self.assertEqual(response.status_code, 302)

        entry = AuditLog.objects.get(
            action=AuditLog.Action.PASSWORD_CHANGE,
            module="accounts",
            user=self.admin,
            record_id=str(self.target.pk),
        )

        self.assertEqual(
            entry.message,
            "Account credentials changed by an administrator.",
        )
        self.assertEqual(entry.old_values, {})
        self.assertEqual(entry.new_values, {})

    def test_disabling_password_revokes_target_sessions(self):
        response = self.client.post(
            self.url,
            {
                "usable_password": "false",
                "unset-password": "1",
            },
        )
        self.assertEqual(response.status_code, 302)

        self.target.refresh_from_db()
        self.assertFalse(self.target.has_usable_password())
        self.assertFalse(
            UserSession.objects.filter(user=self.target).exists()
        )

    def test_audit_failure_rolls_back_password_and_sessions(self):
        keys = [
            self.target_client.session.session_key,
            self.second_client.session.session_key,
        ]

        with patch(
            "apps.accounts.admin.audit.record",
            side_effect=RuntimeError("Simulated audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(self.url, self.payload())

        self.target.refresh_from_db()
        self.assertTrue(
            self.target.check_password("Target-example!482")
        )
        self.assertEqual(
            UserSession.objects.filter(user=self.target).count(),
            2,
        )
        self.assertEqual(
            Session.objects.filter(session_key__in=keys).count(),
            2,
        )
