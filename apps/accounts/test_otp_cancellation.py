from django.test import TestCase
from django.utils import timezone

from .models import OTPChallenge, User
from .otp_cancellation import invalidate_challenge
from .otp_challenges import issue_challenge, verify_challenge


class OTPCancellationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="otp-cancel", email="otp-cancel@example.test", password="Test-password-123!"
        )
        self.binding = "a" * 43
        self.challenge, self.code = issue_challenge(user_id=self.user.pk, binding=self.binding)
        OTPChallenge.objects.filter(pk=self.challenge.pk).update(delivered_at=timezone.now())

    def cancel(self, **overrides):
        args = dict(user_id=self.user.pk, challenge_id=self.challenge.pk, binding=self.binding)
        return invalidate_challenge(**(args | overrides))

    def verify(self):
        return verify_challenge(user_id=self.user.pk, challenge_id=self.challenge.pk,
                                binding=self.binding, code=self.code)

    def test_cancelled_code_cannot_be_consumed(self):
        self.assertTrue(self.cancel())
        self.assertFalse(self.verify())
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertIsNone(self.challenge.consumed_at)

    def test_foreign_account_cannot_cancel(self):
        other = User.objects.create_user(username="otp-cancel-other", email="otp-cancel-other@example.test")
        self.assertFalse(self.cancel(user_id=other.pk))
        self.assertTrue(self.verify())

    def test_foreign_binding_cannot_cancel(self):
        self.assertFalse(self.cancel(binding="b" * 43))
        self.assertTrue(self.verify())

    def test_repeated_cancellation_preserves_timestamp(self):
        self.assertTrue(self.cancel())
        self.challenge.refresh_from_db()
        original = self.challenge.invalidated_at
        self.assertFalse(self.cancel())
        self.challenge.refresh_from_db()
        self.assertEqual(self.challenge.invalidated_at, original)

    def test_consumed_challenge_cannot_be_cancelled(self):
        self.assertTrue(self.verify())
        self.assertFalse(self.cancel())
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.consumed_at)
        self.assertIsNone(self.challenge.invalidated_at)

    def test_invalid_identifiers_do_not_cancel(self):
        for overrides in ({"user_id": True}, {"user_id": -1}, {"challenge_id": ""}, {"binding": ""}):
            self.assertFalse(self.cancel(**overrides))
        self.assertTrue(self.verify())
