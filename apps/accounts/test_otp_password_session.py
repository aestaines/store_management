from django.contrib.auth import authenticate
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase, override_settings

from .models import User
from .otp_assurance import session_assurance
from .otp_password_session import establish_password_session
from .otp_session import ASSURANCE_KEY


@override_settings(OTP_TEST_BYPASS=False)
class OTPPasswordSessionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="password-session", email="password-session@example.com", password="test-password")
        self.actor = authenticate(username=self.user.username, password="test-password")
        self.request = RequestFactory().post("/")
        self.request.user = AnonymousUser()
        self.request.session = SessionStore()
        self.request.session.create()

    def test_password_only_session(self):
        old_key = self.request.session.session_key
        establish_password_session(self.request, self.actor)
        self.assertNotEqual(old_key, self.request.session.session_key)
        self.assertEqual(session_assurance(self.request), "password_only")
        self.assertTrue(self.request.user.is_authenticated)

    def test_opted_in_user_requires_otp(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        with self.assertRaises(PermissionDenied):
            establish_password_session(self.request, self.actor)
        self.assertNotIn("_auth_user_id", self.request.session)

    def test_privileged_account_requires_otp(self):
        User.objects.filter(pk=self.user.pk).update(is_superuser=True, is_staff=True)
        with self.assertRaises(PermissionDenied):
            establish_password_session(self.request, self.actor)

    @override_settings(OTP_TEST_BYPASS=True)
    def test_bypass_distinct_and_preference_preserved(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        establish_password_session(self.request, self.actor)
        self.assertEqual(self.request.session[ASSURANCE_KEY]["method"], "development_bypass")
        self.assertEqual(session_assurance(self.request), "development_bypass")
        self.user.refresh_from_db()
        self.assertTrue(self.user.otp_enabled)
        with self.settings(OTP_TEST_BYPASS=False):
            self.assertIsNone(session_assurance(self.request))

    def test_changed_credentials_rejected(self):
        User.objects.filter(pk=self.user.pk).update(email="changed@example.com")
        with self.assertRaises(PermissionDenied):
            establish_password_session(self.request, self.actor)

    def test_inactive_account_rejected(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            establish_password_session(self.request, self.actor)

    def test_unrecognized_backend_rejected(self):
        self.actor.backend = "untrusted.Backend"
        with self.assertRaises(PermissionDenied):
            establish_password_session(self.request, self.actor)

    def test_existing_authenticated_request_rejected(self):
        self.request.user = self.user
        with self.assertRaises(PermissionDenied):
            establish_password_session(self.request, self.actor)
