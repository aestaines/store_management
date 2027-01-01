from django.core import mail
from django.test import TransactionTestCase, override_settings

from .models import User
from .otp_challenges import issue_challenge, verify_challenge
from .otp_delivery import deliver_challenge
from .otp_purposes import OTPPurpose


@override_settings(APP_ENV="test", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class OTPPurposeTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="purpose-user", email="purpose@example.com", password="test-password"
        )
        self.binding = "p" * 43

    def issue(self, purpose):
        challenge, code = issue_challenge(user_id=self.user.pk, binding=self.binding, purpose=purpose)
        self.assertEqual(challenge.purpose, purpose.value)
        self.assertTrue(deliver_challenge(user_id=self.user.pk, challenge_id=challenge.pk, code=code))
        return challenge, code

    def verify(self, challenge, code, purpose):
        return verify_challenge(user_id=self.user.pk, challenge_id=challenge.pk,
                                binding=self.binding, code=code, purpose=purpose)

    def assert_purpose_isolated(self, issued, wrong):
        challenge, code = self.issue(issued)
        self.assertFalse(self.verify(challenge, code, wrong))
        challenge.refresh_from_db()
        self.assertIsNone(challenge.consumed_at)
        self.assertIsNone(challenge.invalidated_at)
        self.assertEqual(challenge.failed_attempts, 0)
        self.assertTrue(self.verify(challenge, code, issued))
        self.assertFalse(self.verify(challenge, code, issued))

    def test_login_code_cannot_disable_otp(self):
        self.assert_purpose_isolated(OTPPurpose.LOGIN, OTPPurpose.DISABLE_OTP)

    def test_disable_code_cannot_log_in(self):
        self.assert_purpose_isolated(OTPPurpose.DISABLE_OTP, OTPPurpose.LOGIN)

    def test_login_email_copy(self):
        self.issue(OTPPurpose.LOGIN)
        message = mail.outbox[-1]
        self.assertEqual(message.subject, "AESBizNiz sign-in verification")
        for body in (message.body, message.alternatives[0][0]):
            self.assertIn("Verify your sign-in", body)
            self.assertNotIn("disable email OTP protection", body)

    def test_disable_email_copy(self):
        self.issue(OTPPurpose.DISABLE_OTP)
        message = mail.outbox[-1]
        self.assertEqual(message.subject, "AESBizNiz security change verification")
        for body in (message.body, message.alternatives[0][0]):
            self.assertIn("Confirm your security change", body)
            self.assertIn("disable email OTP protection", body)
            self.assertNotIn("Verify your sign-in", body)

    def test_unsupported_purpose_rejected(self):
        with self.assertRaises(ValueError):
            issue_challenge(user_id=self.user.pk, binding=self.binding, purpose="unknown")

    def test_unsupported_verification_purpose_rejected(self):
        challenge, code = self.issue(OTPPurpose.LOGIN)
        self.assertFalse(self.verify(challenge, code, "login"))
        self.assertTrue(self.verify(challenge, code, OTPPurpose.LOGIN))
