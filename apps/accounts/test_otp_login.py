from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings

from .models import User
from .otp_login import LoginDecision, decide_login


@override_settings(OTP_TEST_BYPASS=False)
class OTPLoginDecisionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="login-decision", email="decision@example.com", password="test-password")

    def test_optional_default(self):
        self.assertIs(decide_login(self.user), LoginDecision.PASSWORD_ONLY)

    def test_fresh_preference(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertIs(decide_login(self.user), LoginDecision.OTP_REQUIRED)

    def test_privileged_account(self):
        User.objects.filter(pk=self.user.pk).update(is_superuser=True, is_staff=True)
        self.assertIs(decide_login(self.user), LoginDecision.OTP_REQUIRED)

    @override_settings(OTP_TEST_BYPASS=True)
    def test_bypass_distinct_from_password_only(self):
        self.assertIs(decide_login(self.user), LoginDecision.PASSWORD_ONLY)
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertIs(decide_login(self.user), LoginDecision.DEVELOPMENT_BYPASS)

    def test_changed_password_rejected(self):
        fresh = User.objects.get(pk=self.user.pk)
        fresh.set_password("changed-password")
        fresh.save(update_fields=["password"])
        with self.assertRaises(PermissionDenied):
            decide_login(self.user)

    def test_changed_email_rejected(self):
        User.objects.filter(pk=self.user.pk).update(email="changed@example.com")
        with self.assertRaises(PermissionDenied):
            decide_login(self.user)

    def test_inactive_or_anonymous_rejected(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        for actor in (self.user, AnonymousUser()):
            with self.assertRaises(PermissionDenied):
                decide_login(actor)
