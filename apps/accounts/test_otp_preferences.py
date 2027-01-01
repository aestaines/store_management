from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone
from datetime import timedelta

from apps.audit_logs.models import AuditLog
from .models import User, UserSession
from .otp_preferences import update_otp_preference


class OTPPreferenceUpdateTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="otp-self", email="otp-self@example.test", password="Test-password-123!",
        )

    def update(self, enabled=True, password="Test-password-123!"):
        return update_otp_preference(actor=self.user, enabled=enabled, current_password=password)

    def test_change_audited_and_sessions_revoked(self):
        key = "otp-test-session"
        Session.objects.create(session_key=key, session_data="", expire_date=timezone.now()+timedelta(hours=1))
        UserSession.objects.create(user=self.user, session_key=key)
        self.assertTrue(self.update())
        self.user.refresh_from_db()
        self.assertTrue(self.user.otp_enabled)
        self.assertFalse(Session.objects.filter(session_key=key).exists())
        self.assertFalse(UserSession.objects.filter(user=self.user).exists())
        entry = AuditLog.objects.get(user=self.user, message="Personal OTP preference changed.")
        self.assertEqual(entry.old_values, {"otp_enabled": False})
        self.assertEqual(entry.new_values, {"otp_enabled": True})
        with self.assertRaises(PermissionDenied):
            self.update(enabled=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.otp_enabled)

    def test_wrong_password_and_invalid_input(self):
        for enabled, password in ((True, "wrong"), ("true", "Test-password-123!")):
            with self.assertRaises(ValidationError):
                self.update(enabled, password)
        self.user.refresh_from_db()
        self.assertFalse(self.user.otp_enabled)

    def test_privileged_inactive_and_anonymous_denied(self):
        User.objects.filter(pk=self.user.pk).update(is_superuser=True)
        with self.assertRaises(PermissionDenied):
            self.update()
        User.objects.filter(pk=self.user.pk).update(is_superuser=False, is_active=False)
        with self.assertRaises(PermissionDenied):
            self.update()
        with self.assertRaises(PermissionDenied):
            update_otp_preference(actor=AnonymousUser(), enabled=True, current_password="x")

    def test_no_change_has_no_audit(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertFalse(self.update(enabled=True))
        self.assertFalse(AuditLog.objects.filter(user=self.user, message="Personal OTP preference changed.").exists())

    def test_audit_failure_rolls_back(self):
        with patch("apps.accounts.otp_preferences.audit.record", side_effect=RuntimeError("audit failure")):
            with self.assertRaises(RuntimeError):
                self.update()
        self.user.refresh_from_db()
        self.assertFalse(self.user.otp_enabled)
