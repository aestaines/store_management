from unittest.mock import Mock, patch

from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse

from .otp_login import LoginDecision
from .otp_preauth import KEY
from .secure_login_view import SecureLoginView


class SecureLoginViewTests(SimpleTestCase):
    def setUp(self):
        self.view = SecureLoginView()
        self.view.request = RequestFactory().post("/login/")
        self.view.request.user = AnonymousUser()
        self.view.request.session = SessionStore()
        self.form = Mock()

    @patch("apps.accounts.secure_login_view.establish_password_session")
    @patch("apps.accounts.secure_login_view.start_login", return_value=LoginDecision.OTP_REQUIRED)
    def test_required_otp_does_not_establish_session(self, start, establish):
        response = self.view.form_valid(self.form)
        self.assertEqual(response.url, reverse("accounts:otp_verify"))
        start.assert_called_once_with(self.view.request, self.form.get_user())
        establish.assert_not_called()
        self.assertNotIn("_auth_user_id", self.view.request.session)

    @patch("apps.accounts.secure_login_view.establish_password_session")
    @patch("apps.accounts.secure_login_view.start_login")
    def test_password_and_bypass_use_session_service(self, start, establish):
        for decision in (LoginDecision.PASSWORD_ONLY, LoginDecision.DEVELOPMENT_BYPASS):
            with self.subTest(decision=decision):
                start.return_value = decision
                establish.reset_mock()
                with patch.object(self.view, "get_success_url", return_value="/dashboard/"):
                    response = self.view.form_valid(self.form)
                self.assertEqual(response.url, "/dashboard/")
                establish.assert_called_once_with(self.view.request, self.form.get_user())

    @patch("apps.accounts.secure_login_view.establish_password_session")
    @patch("apps.accounts.secure_login_view.start_login", side_effect=PermissionDenied)
    def test_start_failure_clears_pending_context(self, start, establish):
        self.view.request.session[KEY] = {"pending": True}
        with patch.object(self.view, "form_invalid", return_value=HttpResponse("error")):
            self.view.form_valid(self.form)
        self.assertNotIn(KEY, self.view.request.session)
        self.form.add_error.assert_called_once()
        establish.assert_not_called()

    @patch("apps.accounts.secure_login_view.establish_password_session", side_effect=PermissionDenied)
    @patch("apps.accounts.secure_login_view.start_login", return_value=LoginDecision.PASSWORD_ONLY)
    def test_session_failure_rejects_login(self, start, establish):
        with patch.object(self.view, "form_invalid", return_value=HttpResponse("error")) as invalid:
            self.view.form_valid(self.form)
        invalid.assert_called_once_with(self.form)
        self.assertNotIn("_auth_user_id", self.view.request.session)

    @patch("apps.accounts.views.LoginView.form_invalid", return_value=HttpResponse("error"))
    def test_invalid_password_clears_pending_context(self, invalid):
        self.view.request.session[KEY] = {"pending": True}
        self.view.form_invalid(self.form)
        self.assertNotIn(KEY, self.view.request.session)
        invalid.assert_called_once_with(self.form)
