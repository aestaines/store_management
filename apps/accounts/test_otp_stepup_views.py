from unittest.mock import Mock, patch

from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase

from .otp_stepup_views import start_disable, verify_disable


class OTPStepupViewTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = Mock(is_authenticated=True, pk=1)

    def request(self, method="post", data=None):
        request = getattr(self.factory, method)("/security/", data or {})
        request.user = self.user
        request.session = {}
        request._dont_enforce_csrf_checks = True
        return request

    @patch("apps.accounts.otp_stepup_views.redirect", return_value=HttpResponse(status=302))
    @patch("apps.accounts.otp_stepup_views.start_disable_stepup")
    def test_start_confirms_password(self, start, redirect):
        request = self.request(data={"current_password": "test-password"})
        self.assertEqual(start_disable(request).status_code, 302)
        start.assert_called_once_with(request, "test-password")
        redirect.assert_called_once_with("accounts:otp_disable_verify")

    def test_start_requires_post(self):
        self.assertEqual(start_disable(self.request("get")).status_code, 405)

    def test_csrf_required(self):
        for view in (start_disable, verify_disable):
            request = self.request()
            request._dont_enforce_csrf_checks = False
            self.assertEqual(view(request).status_code, 403)

    @patch("apps.accounts.otp_stepup_views.redirect", return_value=HttpResponse(status=302))
    @patch("apps.accounts.otp_stepup_views.current_stepup", return_value=None)
    def test_missing_state_redirects(self, current, redirect):
        verify_disable(self.request("get"))
        redirect.assert_called_once_with("accounts:profile")

    @patch("apps.accounts.otp_stepup_views.redirect", return_value=HttpResponse(status=302))
    @patch("apps.accounts.otp_stepup_views.clear_stepup")
    @patch("apps.accounts.otp_stepup_views.invalidate_challenge")
    @patch("apps.accounts.otp_stepup_views.current_stepup")
    def test_cancel_clears_state(self, current, invalidate, clear, redirect):
        current.return_value = (self.user, {"challenge_id": "c" * 43, "binding": "b" * 43})
        request = self.request(data={"action": "cancel"})
        verify_disable(request)
        invalidate.assert_called_once_with(user_id=1, challenge_id="c" * 43, binding="b" * 43)
        clear.assert_called_once_with(request)
        redirect.assert_called_once_with("accounts:profile")

    @patch("apps.accounts.otp_stepup_views.redirect", return_value=HttpResponse(status=302))
    @patch("apps.accounts.otp_stepup_views.logout")
    @patch("apps.accounts.otp_stepup_views.verify_disable_stepup", return_value=True)
    @patch("apps.accounts.otp_stepup_views.current_stepup", return_value=(Mock(), {}))
    def test_success_logs_out(self, current, verify, logout, redirect):
        request = self.request(data={"action": "verify", "code": "123456"})
        verify_disable(request)
        verify.assert_called_once_with(request, "123456")
        logout.assert_called_once_with(request)
        redirect.assert_called_once_with("accounts:login")

    @patch("apps.accounts.otp_stepup_views.render", return_value=HttpResponse())
    @patch("apps.accounts.otp_stepup_views.logout")
    @patch("apps.accounts.otp_stepup_views.verify_disable_stepup", return_value=False)
    @patch("apps.accounts.otp_stepup_views.current_stepup", return_value=(Mock(), {}))
    def test_wrong_code_does_not_logout(self, current, verify, logout, render):
        request = self.request(data={"action": "verify", "code": "123456"})
        response = verify_disable(request)
        logout.assert_not_called()
        self.assertTrue(render.call_args.args[2]["error"])
        self.assertIn("no-store", response["Cache-Control"])

    @patch("apps.accounts.otp_stepup_views.current_stepup", return_value=(Mock(), {}))
    def test_unknown_action_denied(self, current):
        with self.assertRaises(PermissionDenied):
            verify_disable(self.request(data={"action": "unknown"}))
