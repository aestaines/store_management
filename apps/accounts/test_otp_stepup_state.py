from unittest.mock import patch

from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory, TestCase

from .models import User
from .otp_stepup_state import KEY, TTL_SECONDS, begin_stepup, current_stepup


class OTPStepupStateTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="stepup-user", email="stepup@example.com",
            password="test-password", otp_enabled=True,
        )
        self.request = RequestFactory().get("/")
        self.request.user = self.user
        self.request.session = SessionStore()
        self.request.session.create()
        assurance = patch("apps.accounts.otp_stepup_state.session_assurance", return_value="email_otp")
        self.assurance = assurance.start()
        self.addCleanup(assurance.stop)

    def test_valid_state(self):
        state = begin_stepup(self.request)
        self.assertIsNotNone(state)
        user, current = current_stepup(self.request)
        self.assertEqual(user.pk, self.user.pk)
        self.assertEqual(current, state)

    def test_expired_state_cleared(self):
        state = begin_stepup(self.request)
        state["started_at"] -= TTL_SECONDS
        self.request.session[KEY] = state
        self.assertIsNone(current_stepup(self.request))
        self.assertNotIn(KEY, self.request.session)

    def test_session_rotation_invalidates_state(self):
        begin_stepup(self.request)
        self.request.session.cycle_key()
        self.assertIsNone(current_stepup(self.request))
        self.assertNotIn(KEY, self.request.session)

    def test_changed_credentials_invalidate_state(self):
        begin_stepup(self.request)
        User.objects.filter(pk=self.user.pk).update(email="changed@example.com")
        self.assertIsNone(current_stepup(self.request))

    def test_privilege_change_invalidates_state(self):
        begin_stepup(self.request)
        User.objects.filter(pk=self.user.pk).update(is_staff=True)
        self.assertIsNone(current_stepup(self.request))

    def test_bypass_cannot_begin(self):
        self.assurance.return_value = "development_bypass"
        self.assertIsNone(begin_stepup(self.request))
        self.assertNotIn(KEY, self.request.session)

    def test_disabled_preference_cannot_begin(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=False)
        self.assertIsNone(begin_stepup(self.request))

    def test_malformed_state_cleared(self):
        for value in ([], {}, {"user_id": True}, {"binding": "invalid"}):
            with self.subTest(value=value):
                self.request.session[KEY] = value
                self.assertIsNone(current_stepup(self.request))
                self.assertNotIn(KEY, self.request.session)
