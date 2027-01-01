from unittest.mock import patch

from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory, TransactionTestCase
from django.utils import timezone

from .models import User
from .otp_purposes import OTPPurpose
from .otp_challenges import issue_challenge
from .otp_stepup_state import KEY, begin_stepup
from .otp_stepup_verify import verify_disable_stepup


class OTPStepupVerifyTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="stepup-verify", email="verify@example.com",
            password="test-password", otp_enabled=True,
        )
        self.request = RequestFactory().post("/")
        self.request.user = self.user
        self.request.session = SessionStore()
        self.request.session.create()
        for target, value in (
            ("otp_stepup_state.session_assurance", "email_otp"),
            ("otp_stepup_verify.allow_request", True),
        ):
            patcher = patch("apps.accounts." + target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        state = begin_stepup(self.request)
        self.challenge, self.code = issue_challenge(user_id=self.user.pk, binding=state["binding"], purpose=OTPPurpose.DISABLE_OTP)
        self.challenge.delivered_at = timezone.now()
        self.challenge.save(update_fields=["delivered_at"])
        state["challenge_id"] = self.challenge.pk
        self.request.session[KEY] = state

    def test_success_and_replay(self):
        with patch("apps.accounts.otp_stepup_verify.terminate_sessions") as revoke:
            self.assertTrue(verify_disable_stepup(self.request, self.code))
            revoke.assert_called_once()
        self.user.refresh_from_db()
        self.challenge.refresh_from_db()
        self.assertFalse(self.user.otp_enabled)
        self.assertIsNotNone(self.challenge.consumed_at)
        self.assertNotIn(KEY, self.request.session)
        self.assertFalse(verify_disable_stepup(self.request, self.code))

    def test_wrong_code_commits_attempt(self):
        wrong = "000000" if self.code != "000000" else "111111"
        self.assertFalse(verify_disable_stepup(self.request, wrong))
        self.challenge.refresh_from_db()
        self.user.refresh_from_db()
        self.assertEqual(self.challenge.failed_attempts, 1)
        self.assertTrue(self.user.otp_enabled)

    def test_expired_challenge(self):
        self.challenge.expires_at = timezone.now()
        self.challenge.save(update_fields=["expires_at"])
        self.assertFalse(verify_disable_stepup(self.request, self.code))
        self.user.refresh_from_db()
        self.assertTrue(self.user.otp_enabled)

    def test_privilege_change_denied(self):
        User.objects.filter(pk=self.user.pk).update(is_staff=True)
        self.assertFalse(verify_disable_stepup(self.request, self.code))
        self.challenge.refresh_from_db()
        self.assertIsNone(self.challenge.consumed_at)

    def test_audit_failure_rolls_back_consumption_and_preference(self):
        with patch("apps.accounts.otp_stepup_verify.audit.record", side_effect=RuntimeError("audit failed")):
            with self.assertRaises(RuntimeError):
                verify_disable_stepup(self.request, self.code)
        self.user.refresh_from_db()
        self.challenge.refresh_from_db()
        self.assertTrue(self.user.otp_enabled)
        self.assertIsNone(self.challenge.consumed_at)
