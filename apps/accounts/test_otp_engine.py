from datetime import timedelta
from unittest.mock import patch

from django.db import transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from .models import OTPChallenge, OTPRateLimit, User
from .otp_engine import request_code, submit_code


@override_settings(APP_ENV="test", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class OTPEngineTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="engine-user", email="engine@example.com", password="test-password")
        self.args = {"user_id": self.user.pk, "binding": "a" * 43, "client_ip": "192.0.2.1"}

    def request(self):
        return request_code(**self.args)

    def submit(self, challenge_id, code="012345"):
        return submit_code(challenge_id=challenge_id, code=code, **self.args)

    @patch("apps.accounts.otp_challenges.generate_code", return_value="012345")
    def test_delivery_and_single_use(self, generate):
        challenge_id = self.request()
        self.assertIsNotNone(challenge_id)
        self.assertIsNotNone(OTPChallenge.objects.get(pk=challenge_id).delivered_at)
        self.assertTrue(self.submit(challenge_id))
        self.assertFalse(self.submit(challenge_id))

    def test_cooldown_rejections_preserve_rate_limit(self):
        self.assertIsNotNone(self.request())
        for _ in range(4):
            self.assertIsNone(self.request())
        OTPChallenge.objects.update(resend_after=timezone.now()-timedelta(seconds=1))
        self.assertIsNone(self.request())
        self.assertEqual(OTPChallenge.objects.count(), 1)
        self.assertTrue(OTPRateLimit.objects.filter(count=5).exists())

    @patch("apps.accounts.otp_challenges.generate_code", return_value="012345")
    def test_resend_invalidates_previous_code(self, generate):
        old = self.request()
        OTPChallenge.objects.update(resend_after=timezone.now()-timedelta(seconds=1))
        new = self.request()
        self.assertIsNotNone(new)
        self.assertNotEqual(old, new)
        self.assertFalse(self.submit(old))
        self.assertTrue(self.submit(new))

    def test_failed_delivery_returns_no_challenge(self):
        with patch("apps.accounts.otp_delivery.EmailMultiAlternatives.send", return_value=0):
            self.assertIsNone(self.request())
        challenge = OTPChallenge.objects.get(user=self.user)
        self.assertIsNotNone(challenge.invalidated_at)
        self.assertFalse(self.submit(challenge.pk))

    @patch("apps.accounts.otp_challenges.generate_code", return_value="012345")
    def test_aggregate_verification_limit(self, generate):
        challenge_id = self.request()
        for _ in range(10):
            self.assertFalse(self.submit("x" * 43))
        self.assertFalse(self.submit(challenge_id))
        self.assertIsNone(OTPChallenge.objects.get(pk=challenge_id).consumed_at)

    def test_outer_transaction_rejected(self):
        with transaction.atomic():
            with self.assertRaises(RuntimeError):
                self.request()
        self.assertFalse(OTPRateLimit.objects.exists())
