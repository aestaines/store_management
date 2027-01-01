from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TransactionTestCase, override_settings
from django.utils import timezone

from .models import User
from .otp_challenges import issue_challenge
from .otp_preauth import KEY, begin_preauth
from .otp_verify_actions import cancel_pending, resend_pending, verify_pending


@override_settings(APP_ENV="test", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class OTPVerificationActionTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="otp-actions", email="actions@example.com", password="test-password")
        self.request = RequestFactory().post("/", REMOTE_ADDR="192.0.2.1")
        self.request.user = AnonymousUser()
        self.request.session = SessionStore()
        self.request.session.create()
        context = begin_preauth(self.request, self.user)
        self.challenge, self.code = issue_challenge(user_id=self.user.pk, binding=context["binding"])
        self.challenge.delivered_at = timezone.now()
        self.challenge.save(update_fields=["delivered_at"])
        context["challenge_id"] = self.challenge.pk
        self.request.session[KEY] = context

    def test_success_consumes_code_without_authenticating(self):
        self.assertEqual(verify_pending(self.request, self.code).pk, self.user.pk)
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.consumed_at)
        self.assertNotIn(KEY, self.request.session)
        self.assertNotIn("_auth_user_id", self.request.session)
        with self.assertRaises(PermissionDenied):
            verify_pending(self.request, self.code)

    def test_wrong_code_retains_pending_context(self):
        wrong = "000000" if self.code != "000000" else "111111"
        self.assertIsNone(verify_pending(self.request, wrong))
        self.challenge.refresh_from_db()
        self.assertEqual(self.challenge.failed_attempts, 1)
        self.assertIn(KEY, self.request.session)

    def test_resend_cooldown(self):
        self.assertFalse(resend_pending(self.request))
        self.assertEqual(self.request.session[KEY]["challenge_id"], self.challenge.pk)

    def test_resend_replaces_challenge(self):
        self.challenge.resend_after = timezone.now() - timedelta(seconds=1)
        self.challenge.save(update_fields=["resend_after"])
        self.assertTrue(resend_pending(self.request))
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertNotEqual(self.request.session[KEY]["challenge_id"], self.challenge.pk)

    def test_cancel_clears_pending_context(self):
        cancel_pending(self.request)
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertNotIn(KEY, self.request.session)
        with self.assertRaises(PermissionDenied):
            verify_pending(self.request, self.code)

    def test_missing_ip_rejected(self):
        self.request.META.pop("REMOTE_ADDR", None)
        with self.assertRaises(PermissionDenied):
            verify_pending(self.request, self.code)

    def test_changed_credentials_after_verification_rejected(self):
        def changed(**kwargs):
            User.objects.filter(pk=self.user.pk).update(email="changed@example.com")
            return True
        with patch("apps.accounts.otp_verify_actions.submit_code", side_effect=changed):
            with self.assertRaises(PermissionDenied):
                verify_pending(self.request, self.code)
        self.assertNotIn(KEY, self.request.session)
