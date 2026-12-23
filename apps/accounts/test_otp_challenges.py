from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.utils import timezone

from .models import OTPChallenge, User
from .otp_challenges import issue_challenge, verify_challenge


class OTPChallengeServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="otp-service", email="otp-service@example.test", password="Test-password-123!")
        self.binding = "a" * 43
        self.challenge, self.code = issue_challenge(user_id=self.user.pk, binding=self.binding)

    def deliver(self):
        OTPChallenge.objects.filter(pk=self.challenge.pk).update(delivered_at=timezone.now())

    def verify(self, **overrides):
        args = dict(user_id=self.user.pk, challenge_id=self.challenge.pk, binding=self.binding, code=self.code)
        return verify_challenge(**(args | overrides))

    def test_issuance_and_cooldown(self):
        self.assertNotEqual(self.challenge.code_digest, self.code)
        self.assertEqual((self.challenge.expires_at - self.challenge.resend_after).total_seconds(), 240)
        with self.assertRaises(PermissionDenied):
            issue_challenge(user_id=self.user.pk, binding=self.binding)

    def test_delivery_required_and_single_use(self):
        self.assertFalse(self.verify())
        self.deliver()
        self.assertTrue(self.verify())
        self.assertFalse(self.verify())
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.consumed_at)

    def test_wrong_code_attempts_persist_and_lock(self):
        self.deliver()
        wrong = "000000" if self.code != "000000" else "111111"
        for attempt in range(1, 6):
            self.assertFalse(self.verify(code=wrong))
            self.challenge.refresh_from_db()
            self.assertEqual(self.challenge.failed_attempts, attempt)
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertFalse(self.verify())

    def test_wrong_binding_and_account(self):
        self.deliver()
        other = User.objects.create_user(username="otp-other", email="otp-other@example.test", password="Test-password-123!")
        self.assertFalse(self.verify(binding="b" * 43))
        self.assertFalse(self.verify(user_id=other.pk))
        self.challenge.refresh_from_db()
        self.assertEqual(self.challenge.failed_attempts, 0)
        self.assertTrue(self.verify())

    def test_expired_and_inactive(self):
        self.deliver()
        OTPChallenge.objects.filter(pk=self.challenge.pk).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertFalse(self.verify())
        OTPChallenge.objects.filter(pk=self.challenge.pk).update(expires_at=timezone.now()+timedelta(minutes=1))
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertFalse(self.verify())
        with self.assertRaises(PermissionDenied):
            issue_challenge(user_id=self.user.pk, binding=self.binding)

    def test_resend_invalidates_old_challenge(self):
        self.deliver()
        OTPChallenge.objects.filter(pk=self.challenge.pk).update(resend_after=timezone.now()-timedelta(seconds=1))
        replacement, code = issue_challenge(user_id=self.user.pk, binding=self.binding)
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertFalse(self.verify())
        OTPChallenge.objects.filter(pk=replacement.pk).update(delivered_at=timezone.now())
        self.assertTrue(self.verify(challenge_id=replacement.pk, code=code))
