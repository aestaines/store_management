from datetime import timedelta

from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory, TestCase
from django.utils import timezone

from .models import User
from .otp_challenges import issue_challenge
from .otp_preauth import KEY, begin_preauth
from .otp_verify_context import verification_context


class OTPVerificationContextTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="verify-context", email="alex@example.com", password="test-password")
        self.request = RequestFactory().get("/")
        self.request.user = AnonymousUser()
        self.request.session = SessionStore()
        self.request.session.create()
        self.pending = begin_preauth(self.request, self.user)
        self.challenge, self.code = issue_challenge(user_id=self.user.pk, binding=self.pending["binding"])
        self.challenge.delivered_at = timezone.now()
        self.challenge.save(update_fields=["delivered_at"])
        self.pending["challenge_id"] = self.challenge.pk
        self.request.session[KEY] = self.pending

    def test_valid_context_exposes_only_display_fields(self):
        context = verification_context(self.request)
        self.assertEqual(context["masked_email"], "a•••@example.com")
        self.assertTrue(context["can_verify"])
        self.assertFalse(context["can_resend"])
        self.assertEqual(set(context), {"masked_email", "expires_at", "can_verify", "can_resend"})

    def test_missing_preauth(self):
        self.request.session.pop(KEY)
        self.assertIsNone(verification_context(self.request))

    def test_wrong_binding(self):
        self.pending["binding"] = "z" * 43
        self.request.session[KEY] = self.pending
        self.assertIsNone(verification_context(self.request))

    def test_unknown_challenge(self):
        self.pending["challenge_id"] = "z" * 43
        self.request.session[KEY] = self.pending
        self.assertIsNone(verification_context(self.request))

    def test_expired_challenge_can_only_resend(self):
        self.challenge.expires_at = timezone.now() - timedelta(seconds=1)
        self.challenge.resend_after = self.challenge.expires_at
        self.challenge.save(update_fields=["expires_at", "resend_after"])
        context = verification_context(self.request)
        self.assertFalse(context["can_verify"])
        self.assertTrue(context["can_resend"])

    def test_consumed_challenge_rejected(self):
        self.challenge.consumed_at = timezone.now()
        self.challenge.save(update_fields=["consumed_at"])
        self.assertIsNone(verification_context(self.request))

    def test_invalidated_challenge_cannot_verify(self):
        self.challenge.invalidated_at = timezone.now()
        self.challenge.save(update_fields=["invalidated_at"])
        self.assertFalse(verification_context(self.request)["can_verify"])

    def test_undelivered_challenge_cannot_verify(self):
        self.challenge.delivered_at = None
        self.challenge.save(update_fields=["delivered_at"])
        self.assertFalse(verification_context(self.request)["can_verify"])
