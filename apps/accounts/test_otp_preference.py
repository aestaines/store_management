from django.test import TestCase

from .models import User
from .authentication_policy import effective_policy, requires_otp


class OTPPreferenceTests(TestCase):
    def test_default_is_off(self):
        user = User.objects.create_user(username="otp-default", email="otp-default@example.test")
        user.refresh_from_db()
        self.assertIs(user.otp_enabled, False)

    def test_preference_persists_and_is_account_specific(self):
        first = User.objects.create_user(username="otp-first", email="otp-first@example.test")
        second = User.objects.create_user(username="otp-second", email="otp-second@example.test")
        for enabled in (True, False):
            first.otp_enabled = enabled
            first.save(update_fields=["otp_enabled"])
            first.refresh_from_db()
            second.refresh_from_db()
            self.assertIs(first.otp_enabled, enabled)
            self.assertIs(second.otp_enabled, False)
            self.assertEqual(requires_otp(effective_policy(role="user"), opted_in=first.otp_enabled), enabled)

    def test_saved_preference_does_not_weaken_privileged_policy(self):
        user = User.objects.create_user(username="otp-privileged", email="otp-privileged@example.test")
        user.refresh_from_db()
        for role in ("platform", "owner", "administrator"):
            with self.subTest(role=role):
                self.assertTrue(requires_otp(effective_policy(role=role), opted_in=user.otp_enabled))
