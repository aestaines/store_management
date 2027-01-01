from unittest.mock import Mock, patch

from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import SimpleTestCase
from django.urls import reverse

from .otp_login import LoginDecision
from .otp_login_integration import complete_login_form


class OTPLoginIntegrationTests(SimpleTestCase):
    def setUp(self):
        self.view = Mock()
        self.view.get_success_url.return_value = "/workspace/"
        self.view.form_invalid.return_value = HttpResponse(status=200)
        self.form = Mock()
        self.actor = self.form.get_user.return_value

    @patch("apps.accounts.otp_login_integration.establish_password_session")
    @patch("apps.accounts.otp_login_integration.start_login")
    def test_password_and_bypass_decisions(self, start, establish):
        for decision in (LoginDecision.PASSWORD_ONLY, LoginDecision.DEVELOPMENT_BYPASS):
            with self.subTest(decision=decision):
                start.reset_mock()
                establish.reset_mock()
                start.return_value = decision
                response = complete_login_form(self.view, self.form)
                start.assert_called_once_with(self.view.request, self.actor)
                establish.assert_called_once_with(self.view.request, self.actor)
                self.assertEqual(response.url, "/workspace/")

    @patch("apps.accounts.otp_login_integration.establish_password_session")
    @patch("apps.accounts.otp_login_integration.start_login")
    def test_required_otp_never_establishes_password_session(self, start, establish):
        start.return_value = LoginDecision.OTP_REQUIRED
        response = complete_login_form(self.view, self.form)
        self.assertEqual(response.url, reverse("accounts:otp_verify"))
        establish.assert_not_called()
        self.view.get_success_url.assert_not_called()

    @patch("apps.accounts.otp_login_integration.establish_password_session")
    @patch("apps.accounts.otp_login_integration.start_login")
    def test_issuance_denial_does_not_fall_back(self, start, establish):
        start.side_effect = PermissionDenied("internal detail")
        response = complete_login_form(self.view, self.form)
        establish.assert_not_called()
        self.view.get_success_url.assert_not_called()
        self.form.add_error.assert_called_once_with(None, "Unable to complete sign-in. Please try again.")
        self.view.form_invalid.assert_called_once_with(self.form)
        self.assertIs(response, self.view.form_invalid.return_value)

    @patch("apps.accounts.otp_login_integration.establish_password_session")
    @patch("apps.accounts.otp_login_integration.start_login")
    def test_session_denial_does_not_redirect(self, start, establish):
        start.return_value = LoginDecision.PASSWORD_ONLY
        establish.side_effect = PermissionDenied
        complete_login_form(self.view, self.form)
        self.view.get_success_url.assert_not_called()
        self.view.form_invalid.assert_called_once_with(self.form)

    @patch("apps.accounts.otp_login_integration.establish_password_session")
    @patch("apps.accounts.otp_login_integration.start_login")
    def test_unknown_decision_is_denied(self, start, establish):
        start.return_value = None
        complete_login_form(self.view, self.form)
        establish.assert_not_called()
        self.view.get_success_url.assert_not_called()
        self.view.form_invalid.assert_called_once_with(self.form)
