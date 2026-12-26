from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from .models import User
from .otp_assurance import session_assurance
from .otp_preauth import credential_digest
from .otp_session import ASSURANCE_KEY


@override_settings(OTP_TEST_BYPASS=False, SESSION_COOKIE_AGE=3600)
class OTPAssuranceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="assurance", email="assurance@example.com", password="test-password")
        self.request = RequestFactory().get("/")
        self.request.user = self.user
        self.request.session = SessionStore()

    def record(self, method, **changes):
        self.request.session[ASSURANCE_KEY] = {
            "method": method, "user_id": self.user.pk,
            "credential_digest": credential_digest(self.user),
            "verified_at": int(timezone.now().timestamp()), **changes,
        }

    def test_password_only_revalidated_against_preference(self):
        self.record("password_only")
        self.assertEqual(session_assurance(self.request), "password_only")
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertIsNone(session_assurance(self.request))

    def test_promotion_requires_otp(self):
        self.record("password_only")
        User.objects.filter(pk=self.user.pk).update(is_superuser=True, is_staff=True)
        self.assertIsNone(session_assurance(self.request))
        self.record("email_otp")
        self.assertEqual(session_assurance(self.request), "email_otp")

    def test_bypass_only_when_enabled(self):
        self.record("development_bypass")
        self.assertIsNone(session_assurance(self.request))
        with self.settings(OTP_TEST_BYPASS=True):
            self.assertEqual(session_assurance(self.request), "development_bypass")
        self.assertIsNone(session_assurance(self.request))

    def test_changed_credentials_rejected(self):
        self.record("email_otp")
        User.objects.filter(pk=self.user.pk).update(email="changed@example.com")
        self.assertIsNone(session_assurance(self.request))

    def test_deactivated_account_rejected(self):
        self.record("email_otp")
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertIsNone(session_assurance(self.request))

    def test_invalid_timestamps_rejected(self):
        now = int(timezone.now().timestamp())
        for timestamp in (now - 3601, now + 60, "123", True):
            with self.subTest(timestamp=timestamp):
                self.record("email_otp", verified_at=timestamp)
                self.assertIsNone(session_assurance(self.request))

    def test_missing_or_malformed_record_rejected(self):
        self.assertIsNone(session_assurance(self.request))
        for record in ([], {}, {"user_id": True}):
            self.request.session[ASSURANCE_KEY] = record
            self.assertIsNone(session_assurance(self.request))
        self.record("email_otp", user_id=self.user.pk + 1)
        self.assertIsNone(session_assurance(self.request))
        self.record("unknown")
        self.assertIsNone(session_assurance(self.request))
