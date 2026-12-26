from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.db import transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from .models import User
from .otp_challenges import issue_challenge, verify_challenge
from .otp_delivery import deliver_challenge


@override_settings(APP_ENV="test", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class OTPDeliveryTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="otp-delivery", email="otp@example.com", password="test-password")
        self.binding = "a" * 43
        self.challenge, self.code = issue_challenge(user_id=self.user.pk, binding=self.binding)

    def deliver(self, code=None):
        return deliver_challenge(user_id=self.user.pk, challenge_id=self.challenge.pk, code=self.code if code is None else code)

    def verify(self):
        return verify_challenge(user_id=self.user.pk, challenge_id=self.challenge.pk, binding=self.binding, code=self.code)

    def test_multipart_delivery_and_verification(self):
        self.assertFalse(self.verify())
        self.assertTrue(self.deliver())
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.delivered_at)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, [self.user.email])
        self.assertIn(self.code, message.body)
        self.assertIn(self.code, message.alternatives[0][0])
        self.assertEqual(message.alternatives[0][1], "text/html")
        self.assertTrue(self.verify())

    def test_duplicate_delivery_rejected(self):
        self.assertTrue(self.deliver())
        self.assertFalse(self.deliver())
        self.assertEqual(len(mail.outbox), 1)

    def test_transport_exception_invalidates(self):
        with patch("apps.accounts.otp_delivery.EmailMultiAlternatives.send", side_effect=RuntimeError("transport failed")):
            self.assertFalse(self.deliver())
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertIsNone(self.challenge.delivered_at)
        self.assertFalse(self.verify())

    def test_zero_messages_sent_invalidates(self):
        with patch("apps.accounts.otp_delivery.EmailMultiAlternatives.send", return_value=0):
            self.assertFalse(self.deliver())
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertFalse(self.verify())

    def test_expired_challenge_rejected(self):
        self.challenge.expires_at = timezone.now() - timedelta(seconds=1)
        self.challenge.save(update_fields=["expires_at"])
        self.assertFalse(self.deliver())
        self.assertFalse(self.verify())

    def test_wrong_code_rejected(self):
        wrong = "000000" if self.code != "000000" else "111111"
        self.assertFalse(self.deliver(wrong))
        self.assertFalse(self.verify())

    def test_uncommitted_delivery_rejected(self):
        with transaction.atomic():
            with self.assertRaises(RuntimeError):
                self.deliver()

    @override_settings(APP_ENV="production")
    def test_production_memory_transport_invalidates_without_sending(self):
        with patch("apps.accounts.otp_delivery.EmailMultiAlternatives.send") as send:
            self.assertFalse(self.deliver())
            send.assert_not_called()
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertIsNone(self.challenge.delivered_at)
        self.assertFalse(self.verify())

    def test_send_runs_outside_transaction_and_reservation_blocks_duplicate(self):
        observations = []
        def send(**kwargs):
            self.challenge.refresh_from_db()
            observations.append((transaction.get_autocommit(), self.challenge.delivery_started_at is not None, self.deliver(), self.verify()))
            return 1
        with patch("apps.accounts.otp_delivery.EmailMultiAlternatives.send", side_effect=send) as transport:
            self.assertTrue(self.deliver())
            transport.assert_called_once()
        self.assertEqual(observations, [(True, True, False, False)])
        self.assertTrue(self.verify())

    def test_credentials_changed_during_send_invalidate(self):
        def send(**kwargs):
            User.objects.filter(pk=self.user.pk).update(email="changed@example.com")
            return 1
        with patch("apps.accounts.otp_delivery.EmailMultiAlternatives.send", side_effect=send):
            self.assertFalse(self.deliver())
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertIsNone(self.challenge.delivered_at)
        self.assertFalse(self.verify())

    def test_password_changed_during_send_invalidates(self):
        def send(**kwargs):
            self.user.set_password("new-test-password")
            self.user.save(update_fields=["password"])
            return 1
        with patch("apps.accounts.otp_delivery.EmailMultiAlternatives.send", side_effect=send):
            self.assertFalse(self.deliver())
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertIsNone(self.challenge.delivered_at)

    def test_cancel_during_send_prevents_finalization(self):
        from .otp_cancellation import invalidate_challenge
        def send(**kwargs):
            invalidate_challenge(user_id=self.user.pk, challenge_id=self.challenge.pk, binding=self.binding)
            return 1
        with patch("apps.accounts.otp_delivery.EmailMultiAlternatives.send", side_effect=send):
            self.assertFalse(self.deliver())
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertIsNone(self.challenge.delivered_at)
        self.assertFalse(self.verify())

    def test_deactivation_during_send_invalidates(self):
        def send(**kwargs):
            User.objects.filter(pk=self.user.pk).update(is_active=False)
            return 1
        with patch("apps.accounts.otp_delivery.EmailMultiAlternatives.send", side_effect=send):
            self.assertFalse(self.deliver())
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertIsNone(self.challenge.delivered_at)

    def test_expiry_during_send_invalidates(self):
        def send(**kwargs):
            type(self.challenge).objects.filter(pk=self.challenge.pk).update(expires_at=timezone.now()-timedelta(seconds=1))
            return 1
        with patch("apps.accounts.otp_delivery.EmailMultiAlternatives.send", side_effect=send):
            self.assertFalse(self.deliver())
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertIsNone(self.challenge.delivered_at)

    def assert_invalidated(self):
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertIsNone(self.challenge.consumed_at)

    def test_email_changed_before_delivery(self):
        User.objects.filter(pk=self.user.pk).update(email="new@example.com")
        with patch("apps.accounts.otp_delivery.EmailMultiAlternatives.send") as send:
            self.assertFalse(self.deliver())
            send.assert_not_called()
        self.assert_invalidated()

    def test_password_changed_before_delivery(self):
        self.user.set_password("changed-password")
        self.user.save(update_fields=["password"])
        with patch("apps.accounts.otp_delivery.EmailMultiAlternatives.send") as send:
            self.assertFalse(self.deliver())
            send.assert_not_called()
        self.assert_invalidated()

    def test_email_changed_after_delivery(self):
        self.assertTrue(self.deliver())
        User.objects.filter(pk=self.user.pk).update(email="new@example.com")
        self.assertFalse(self.verify())
        self.assert_invalidated()

    def test_password_changed_after_delivery(self):
        self.assertTrue(self.deliver())
        self.user.set_password("changed-password")
        self.user.save(update_fields=["password"])
        self.assertFalse(self.verify())
        self.assert_invalidated()

    def test_legacy_empty_digest_cannot_be_delivered(self):
        type(self.challenge).objects.filter(pk=self.challenge.pk).update(credential_digest="")
        with patch("apps.accounts.otp_delivery.EmailMultiAlternatives.send") as send:
            self.assertFalse(self.deliver())
            send.assert_not_called()
        self.assert_invalidated()

    def test_legacy_empty_digest_cannot_be_verified(self):
        self.assertTrue(self.deliver())
        type(self.challenge).objects.filter(pk=self.challenge.pk).update(credential_digest="")
        self.assertFalse(self.verify())
        self.assert_invalidated()
