from unittest.mock import patch
from datetime import timedelta

from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory, TestCase
from django.utils import timezone

from .models import User
from .otp_preauth import KEY, TTL_SECONDS, begin_preauth, current_preauth, clear_preauth


class OTPPreauthTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="preauth-user", email="preauth@example.com", password="test-password")
        self.request = RequestFactory().get("/")
        self.request.user = AnonymousUser()
        self.request.session = SessionStore()
        self.request.session.create()

    def begin(self):
        return begin_preauth(self.request, self.user)

    def test_rotates_session_without_authenticating(self):
        old_key = self.request.session.session_key
        context = self.begin()
        self.assertNotEqual(old_key, self.request.session.session_key)
        self.assertNotIn("_auth_user_id", self.request.session)
        self.assertEqual(current_preauth(self.request)[0].pk, self.user.pk)
        self.assertEqual(len(context["binding"]), 43)
        self.assertNotEqual(context["credential_digest"], self.user.password)

    def test_password_change_invalidates(self):
        self.begin()
        self.user.set_password("changed-password")
        self.user.save(update_fields=["password"])
        self.assertIsNone(current_preauth(self.request))
        self.assertNotIn(KEY, self.request.session)

    def test_email_change_invalidates(self):
        self.begin()
        self.user.email = "changed@example.com"
        self.user.save(update_fields=["email"])
        self.assertIsNone(current_preauth(self.request))

    def test_deactivation_invalidates(self):
        self.begin()
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertIsNone(current_preauth(self.request))

    def test_expiration_invalidates(self):
        self.begin()
        with patch("apps.accounts.otp_preauth.timezone.now", return_value=timezone.now()+timedelta(seconds=TTL_SECONDS+1)):
            self.assertIsNone(current_preauth(self.request))

    def test_malformed_context_cleared(self):
        for value in ([], {}, {"user_id": True}, {"user_id": self.user.pk, "started_at": "bad"}):
            self.request.session[KEY] = value
            self.assertIsNone(current_preauth(self.request))
            self.assertNotIn(KEY, self.request.session)

    def test_authenticated_request_rejected(self):
        self.begin()
        self.request.user = self.user
        self.assertIsNone(current_preauth(self.request))
        with self.assertRaises(ValueError):
            self.begin()

    def test_cancel_clears_context(self):
        self.begin()
        clear_preauth(self.request)
        self.assertIsNone(current_preauth(self.request))
