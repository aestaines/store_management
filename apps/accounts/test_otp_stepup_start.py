from unittest.mock import patch

from django.contrib.sessions.backends.db import SessionStore
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase

from .models import User
from .otp_purposes import OTPPurpose
from .otp_stepup_start import start_disable_stepup
from .otp_stepup_state import KEY


class OTPStepupStartTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="stepup-start", email="start@example.com",
            password="test-password", otp_enabled=True,
        )
        self.request = RequestFactory().post("/")
        self.request.user = self.user
        self.request.session = SessionStore()
        self.request.session.create()
        for target, value, name in (
            ("otp_stepup_state.session_assurance", "email_otp", "assurance"),
            ("otp_stepup_start.allow_request", True, "quota"),
            ("otp_stepup_start.request_code", "a" * 43, "issue"),
        ):
            patcher = patch("apps.accounts." + target, return_value=value)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def test_success_stores_challenge(self):
        challenge = start_disable_stepup(self.request, "test-password")
        state = self.request.session[KEY]
        self.assertEqual(state["challenge_id"], challenge)
        self.issue.assert_called_once_with(
            user_id=self.user.pk, binding=state["binding"], client_ip="127.0.0.1", purpose=OTPPurpose.DISABLE_OTP,
        )

    def test_wrong_password_denied(self):
        with self.assertRaises(PermissionDenied):
            start_disable_stepup(self.request, "wrong")
        self.issue.assert_not_called()
        self.assertNotIn(KEY, self.request.session)

    def test_quota_denied(self):
        self.quota.return_value = False
        with self.assertRaises(PermissionDenied):
            start_disable_stepup(self.request, "test-password")
        self.issue.assert_not_called()

    def test_bypass_denied(self):
        self.assurance.return_value = "development_bypass"
        with self.assertRaises(PermissionDenied):
            start_disable_stepup(self.request, "test-password")
        self.issue.assert_not_called()

    def test_failed_delivery_clears_state(self):
        self.issue.return_value = None
        with self.assertRaises(PermissionDenied):
            start_disable_stepup(self.request, "test-password")
        self.assertNotIn(KEY, self.request.session)

    def test_credential_change_during_issuance_clears_state(self):
        def issue(**kwargs):
            User.objects.filter(pk=self.user.pk).update(email="changed@example.com")
            return "a" * 43
        self.issue.side_effect = issue
        with self.assertRaises(PermissionDenied):
            start_disable_stepup(self.request, "test-password")
        self.assertNotIn(KEY, self.request.session)
