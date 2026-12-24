from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TransactionTestCase, override_settings
from django.core import mail

from .models import User
from .otp_login import LoginDecision
from .otp_login_start import start_login
from .otp_preauth import KEY, current_preauth


@override_settings(APP_ENV="test", OTP_TEST_BYPASS=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class OTPLoginStartTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="otp-start", email="start@example.com", password="test-password")
        self.request = RequestFactory().post("/", REMOTE_ADDR="192.0.2.1")
        self.request.user = AnonymousUser()
        self.request.session = SessionStore()
        self.request.session.create()

    def require_otp(self):
        self.user.otp_enabled = True
        self.user.save(update_fields=["otp_enabled"])

    def test_password_only_has_no_pending_context(self):
        self.assertIs(start_login(self.request, self.user), LoginDecision.PASSWORD_ONLY)
        self.assertNotIn(KEY, self.request.session)
        self.assertFalse(self.request.user.is_authenticated)

    def test_delivered_challenge_remains_unauthenticated(self):
        self.require_otp()
        self.assertIs(start_login(self.request, self.user), LoginDecision.OTP_REQUIRED)
        user, context = current_preauth(self.request)
        self.assertEqual(user.pk, self.user.pk)
        self.assertTrue(context["challenge_id"])
        self.assertEqual(len(mail.outbox), 1)
        self.assertFalse(self.request.user.is_authenticated)
        self.assertNotIn("_auth_user_id", self.request.session)

    @override_settings(OTP_TEST_BYPASS=True)
    def test_bypass_does_not_create_challenge(self):
        self.require_otp()
        self.assertIs(start_login(self.request, self.user), LoginDecision.DEVELOPMENT_BYPASS)
        self.assertNotIn(KEY, self.request.session)

    def test_missing_ip_rejected(self):
        self.require_otp()
        self.request.META.pop("REMOTE_ADDR", None)
        with self.assertRaises(PermissionDenied):
            start_login(self.request, self.user)
        self.assertNotIn(KEY, self.request.session)

    def test_delivery_failure_clears_context(self):
        self.require_otp()
        with patch("apps.accounts.otp_login_start.request_code", return_value=None):
            with self.assertRaises(PermissionDenied):
                start_login(self.request, self.user)
        self.assertNotIn(KEY, self.request.session)

    def test_engine_exception_clears_context(self):
        self.require_otp()
        with patch("apps.accounts.otp_login_start.request_code", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                start_login(self.request, self.user)
        self.assertNotIn(KEY, self.request.session)

    def test_authenticated_request_rejected(self):
        self.request.user = self.user
        with self.assertRaises(PermissionDenied):
            start_login(self.request, self.user)
