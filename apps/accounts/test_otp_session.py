from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase, override_settings

from .models import User
from .otp_preauth import KEY, begin_preauth, credential_digest
from .otp_session import ASSURANCE_KEY, establish_verified_session


class OTPVerifiedSessionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="otp-final", email="final@example.com", password="test-password")
        self.request = RequestFactory().post("/")
        self.request.user = AnonymousUser()
        self.request.session = SessionStore()
        self.request.session.create()
        begin_preauth(self.request, self.user)

    def test_session_rotated_and_assurance_recorded(self):
        old_key = self.request.session.session_key
        user = establish_verified_session(self.request, self.user)
        self.assertEqual(user.pk, self.user.pk)
        self.assertNotEqual(self.request.session.session_key, old_key)
        self.assertEqual(self.request.session["_auth_user_id"], str(user.pk))
        self.assertNotIn(KEY, self.request.session)
        assurance = self.request.session[ASSURANCE_KEY]
        self.assertEqual(assurance["method"], "email_otp")
        self.assertEqual(assurance["user_id"], user.pk)
        self.assertEqual(assurance["credential_digest"], credential_digest(user))
        self.assertTrue(self.request.user.is_authenticated)

    def test_changed_email_rejected(self):
        User.objects.filter(pk=self.user.pk).update(email="changed@example.com")
        with self.assertRaises(PermissionDenied):
            establish_verified_session(self.request, self.user)
        self.assertNotIn("_auth_user_id", self.request.session)

    def test_changed_password_rejected(self):
        fresh = User.objects.get(pk=self.user.pk)
        fresh.set_password("new-password")
        fresh.save(update_fields=["password"])
        with self.assertRaises(PermissionDenied):
            establish_verified_session(self.request, self.user)
        self.assertNotIn("_auth_user_id", self.request.session)

    def test_inactive_account_rejected(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            establish_verified_session(self.request, self.user)

    def test_existing_authenticated_request_rejected(self):
        self.request.user = self.user
        with self.assertRaises(PermissionDenied):
            establish_verified_session(self.request, self.user)

    @override_settings(AUTHENTICATION_BACKENDS=[])
    def test_unavailable_backend_rejected(self):
        with self.assertRaises(PermissionDenied):
            establish_verified_session(self.request, self.user)
        self.assertNotIn("_auth_user_id", self.request.session)
