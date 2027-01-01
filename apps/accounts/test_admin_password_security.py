"""Regression tests for administrative credential management."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.test import Client, TestCase, TransactionTestCase, override_settings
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

        new_admin_key = self.client.session.session_key

        self.assertNotEqual(admin_key, new_admin_key)

        self.assertFalse(
            UserSession.objects.filter(
                user=self.admin,
                session_key=admin_key,
            ).exists()
        )

        self.assertTrue(
            UserSession.objects.filter(
                user=self.admin,
                session_key=new_admin_key,
            ).exists()
        )

        self.assertFalse(
            Session.objects.filter(
                session_key=admin_key,
            ).exists()
        )

        self.assertTrue(
            Session.objects.filter(
                session_key=new_admin_key,
            ).exists()
        )

        self.assertTrue(
            Session.objects.filter(
                session_key=other_key,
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


@override_settings(
    APP_ENV="test",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    OTP_LOGIN_INTEGRATION_ENABLED=True,
    OTP_TEST_BYPASS=False,
)
class AdminPasswordOTPIntegrationTests(TransactionTestCase):

    def setUp(self):
        self.admin_password = "Quartz!River#7294"
        self.target_password = "Silver!Mountain#482"
        self.new_password = "Copper!Forest#963"

        self.admin = User.objects.create_superuser(
            username="otp-security-admin",
            email="otp-security-admin@example.test",
            password=self.admin_password,
        )

        self.target = User.objects.create_user(
            username="otp-security-target",
            email="otp-security-target@example.test",
            password=self.target_password,
        )

        self.login_url = reverse("accounts:login")
        self.verify_url = reverse("accounts:otp_verify")
        self.profile_url = reverse("accounts:profile")

        self.reset_url = reverse(
            "admin:auth_user_password_change",
            args=[self.target.pk],
        )

        self.target_client = Client()

    def login_admin_with_otp(self):
        import re
        from django.core import mail

        response = self.client.post(
            self.login_url,
            {
                "username": self.admin.username,
                "password": self.admin_password,
            },
            REMOTE_ADDR="192.0.2.51",
        )

        self.assertRedirects(
            response,
            self.verify_url,
            fetch_redirect_response=False,
        )

        self.assertNotIn(
            "_auth_user_id",
            self.client.session,
        )

        self.assertEqual(
            mail.outbox[-1].to,
            [self.admin.email],
        )

        code = re.search(
            r"\b[0-9]{6}\b",
            mail.outbox[-1].body,
        ).group()

        response = self.client.post(
            self.verify_url,
            {"action": "verify", "code": code},
            REMOTE_ADDR="192.0.2.51",
        )

        self.assertEqual(response.status_code, 302)

        self.assertEqual(
            self.client.session.get("_auth_user_id"),
            str(self.admin.pk),
        )

        self.assertEqual(
            self.client.get(self.profile_url).status_code,
            200,
        )

    def login_target(self, client, password):
        return client.post(
            self.login_url,
            {
                "username": self.target.username,
                "password": password,
            },
            REMOTE_ADDR="192.0.2.52",
        )

    def reset_payload(self):
        return {
            "usable_password": "true",
            "password1": self.new_password,
            "password2": self.new_password,
        }

    def test_admin_reset_preserves_verified_otp_session(self):
        self.login_admin_with_otp()

        old_key = self.client.session.session_key

        response = self.client.post(
            self.reset_url,
            self.reset_payload(),
        )

        self.assertEqual(response.status_code, 302)

        new_key = self.client.session.session_key

        self.assertNotEqual(old_key, new_key)

        self.assertFalse(
            UserSession.objects.filter(
                user=self.admin,
                session_key=old_key,
            ).exists()
        )

        self.assertTrue(
            UserSession.objects.filter(
                user=self.admin,
                session_key=new_key,
            ).exists()
        )

        self.assertFalse(
            Session.objects.filter(
                session_key=old_key,
            ).exists()
        )

        self.assertEqual(
            self.client.get(self.profile_url).status_code,
            200,
        )

        self.assertEqual(
            self.client.get(reverse("admin:index")).status_code,
            200,
        )

        self.assertEqual(
            self.client.session.get("_auth_user_id"),
            str(self.admin.pk),
        )

    def test_admin_reset_revokes_target_authenticated_session(self):
        self.login_admin_with_otp()

        response = self.login_target(
            self.target_client,
            self.target_password,
        )

        self.assertEqual(response.status_code, 302)

        self.assertEqual(
            self.target_client.session.get("_auth_user_id"),
            str(self.target.pk),
        )

        target_key = self.target_client.session.session_key

        response = self.client.post(
            self.reset_url,
            self.reset_payload(),
        )

        self.assertEqual(response.status_code, 302)

        self.assertFalse(
            UserSession.objects.filter(
                user=self.target,
            ).exists()
        )

        self.assertFalse(
            Session.objects.filter(
                session_key=target_key,
            ).exists()
        )

        response = self.target_client.get(self.profile_url)

        self.assertEqual(response.status_code, 302)

        self.assertNotIn(
            "_auth_user_id",
            self.target_client.session,
        )

        self.target.refresh_from_db()

        self.assertTrue(
            self.target.check_password(self.new_password)
        )

        self.assertFalse(
            self.target.check_password(self.target_password)
        )

        fresh_client = Client()

        response = self.login_target(
            fresh_client,
            self.new_password,
        )

        self.assertEqual(response.status_code, 302)

        self.assertEqual(
            fresh_client.session.get("_auth_user_id"),
            str(self.target.pk),
        )

        self.assertEqual(
            fresh_client.get(self.profile_url).status_code,
            200,
        )

    def test_unverified_admin_cannot_reset_target_password(self):
        response = self.client.post(
            self.login_url,
            {
                "username": self.admin.username,
                "password": self.admin_password,
            },
            REMOTE_ADDR="192.0.2.53",
        )

        self.assertRedirects(
            response,
            self.verify_url,
            fetch_redirect_response=False,
        )

        response = self.client.post(
            self.reset_url,
            self.reset_payload(),
        )

        self.assertIn(response.status_code, (302, 403))

        self.assertNotIn(
            "_auth_user_id",
            self.client.session,
        )

        self.target.refresh_from_db()

        self.assertTrue(
            self.target.check_password(self.target_password)
        )

        self.assertFalse(
            self.target.check_password(self.new_password)
        )


@override_settings(
    OTP_LOGIN_INTEGRATION_ENABLED=False,
    OTP_TEST_BYPASS=False,
)
class AdminPasswordConcurrencyTests(TransactionTestCase):
    """Verify simultaneous administrative credential changes."""

    def test_concurrent_resets_preserve_session_integrity(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        from django.db import close_old_connections, connections

        if not connections["default"].features.has_select_for_update:
            self.skipTest("Database does not support row-level locking.")

        first_admin = User.objects.create_superuser(
            username="concurrent-admin-one",
            email="concurrent-one@example.test",
            password="Quartz!River#7294",
        )

        second_admin = User.objects.create_superuser(
            username="concurrent-admin-two",
            email="concurrent-two@example.test",
            password="Silver!Mountain#482",
        )

        target = User.objects.create_user(
            username="concurrent-target",
            email="concurrent-target@example.test",
            password="Copper!Forest#963",
        )

        target_client = Client()
        target_client.force_login(target)
        target_key = target_client.session.session_key

        first_client = Client()
        first_client.force_login(first_admin)

        second_client = Client()
        second_client.force_login(second_admin)

        url = reverse(
            "admin:auth_user_password_change",
            args=[target.pk],
        )

        barrier = Barrier(2)

        passwords = (
            "Emerald!Valley#7291",
            "Sapphire!Ocean#4826",
        )

        def reset(client, password):
            close_old_connections()

            try:
                barrier.wait(timeout=20)

                response = client.post(
                    url,
                    {
                        "usable_password": "true",
                        "password1": password,
                        "password2": password,
                    },
                )

                return response.status_code

            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(
                reset, first_client, passwords[0]
            )
            second = pool.submit(
                reset, second_client, passwords[1]
            )

            results = (
                first.result(timeout=60),
                second.result(timeout=60),
            )

        self.assertEqual(results, (302, 302))

        from apps.audit_logs.models import AuditLog

        self.assertEqual(
            AuditLog.objects.filter(
                message="Account credentials changed by an administrator.",
            ).count(),
            2,
        )

        target.refresh_from_db()

        self.assertEqual(
            sum(target.check_password(p) for p in passwords),
            1,
        )

        self.assertFalse(
            target.check_password("Copper!Forest#963")
        )

        self.assertFalse(
            UserSession.objects.filter(user=target).exists()
        )

        self.assertFalse(
            Session.objects.filter(
                session_key=target_key,
            ).exists()
        )

        for admin, client in (
            (first_admin, first_client),
            (second_admin, second_client),
        ):
            session_key = client.session.session_key

            self.assertTrue(
                UserSession.objects.filter(
                    user=admin,
                    session_key=session_key,
                ).exists()
            )

            self.assertEqual(
                client.session.get("_auth_user_id"),
                str(admin.pk),
            )

            self.assertEqual(
                client.get(reverse("admin:index")).status_code,
                200,
            )
