from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from .models import OTPChallenge, User
from .otp_crypto import generate_challenge_id


class OTPChallengeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="otp-challenge", email="otp-challenge@example.test")
        self.now = timezone.now()

    def create(self, **overrides):
        fields = dict(id=generate_challenge_id(), user=self.user,
                      code_digest="a" * 64, session_binding_digest="b" * 64,
                      expires_at=self.now + timedelta(minutes=5),
                      resend_after=self.now + timedelta(minutes=1))
        return OTPChallenge.objects.create(**(fields | overrides))

    def test_initial_state(self):
        challenge = self.create()
        challenge.refresh_from_db()
        self.assertEqual(challenge.failed_attempts, 0)
        self.assertIsNone(challenge.delivered_at)
        self.assertIsNone(challenge.consumed_at)
        self.assertIsNone(challenge.invalidated_at)
        self.assertEqual(challenge.user_id, self.user.pk)

    def test_attempt_limit_constraint(self):
        self.create(failed_attempts=5)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create(failed_attempts=6)

    def test_terminal_states_mutually_exclusive(self):
        self.create(consumed_at=self.now)
        self.create(invalidated_at=self.now)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create(consumed_at=self.now, invalidated_at=self.now)

    def test_duplicate_challenge_rejected(self):
        challenge = self.create()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create(id=challenge.pk)
