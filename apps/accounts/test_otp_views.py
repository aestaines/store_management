from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import RequestFactory, TestCase

from .otp_views import verify_login


class OTPControllerTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.context = {"masked_email": "a@example.com", "can_resend": True}

    def request(self, method="get", data=None):
        request = getattr(self.factory, method)("/otp/", data or {})
        request.user = AnonymousUser()
        request.session = SessionStore()
        request._dont_enforce_csrf_checks = True
        return request

    @patch("apps.accounts.otp_views.verification_context", return_value=None)
    def test_missing_pending_context_redirects(self, context):
        response = verify_login(self.request())
        self.assertEqual(response.status_code, 302)

    @patch("apps.accounts.otp_views.render", return_value=HttpResponse("verification"))
    @patch("apps.accounts.otp_views.verification_context")
    def test_get_renders_verification(self, context, render):
        context.return_value = self.context
        response = verify_login(self.request())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(render.call_args.args[1], "accounts/otp_verify.html")
        self.assertIn("no-store", response["Cache-Control"])

    @patch("apps.accounts.otp_views.verification_context")
    def test_cancel_redirects(self, context):
        context.return_value = self.context
        response = verify_login(self.request("post", {"action": "cancel"}))
        self.assertEqual(response.status_code, 302)

    @patch("apps.accounts.otp_views.render", return_value=HttpResponse("verification"))
    @patch("apps.accounts.otp_views.verify_pending", return_value=None)
    @patch("apps.accounts.otp_views.verification_context")
    def test_wrong_code_renders_error(self, context, verify, render):
        context.return_value = self.context
        response = verify_login(self.request("post", {"action": "verify", "code": "123456"}))
        self.assertEqual(response.status_code, 200)
        self.assertIn("error", render.call_args.args[2])

    @patch("apps.accounts.otp_views.verify_pending", side_effect=PermissionDenied)
    @patch("apps.accounts.otp_views.verification_context")
    def test_invalid_context_redirects(self, context, verify):
        context.return_value = self.context
        response = verify_login(self.request("post", {"action": "verify", "code": "123456"}))
        self.assertEqual(response.status_code, 302)

    def test_post_requires_csrf(self):
        request = self.request("post", {"action": "cancel"})
        request._dont_enforce_csrf_checks = False
        self.assertEqual(verify_login(request).status_code, 403)

    def test_unsupported_method_rejected(self):
        request = self.factory.put("/otp/")
        # Isolate method validation; CSRF rejection is tested separately.
        request._dont_enforce_csrf_checks = True
        self.assertEqual(verify_login(request).status_code, 405)

    @patch("apps.accounts.views.LoginView.get_default_redirect_url", return_value="/dashboard/")
    @patch("apps.accounts.otp_views.establish_verified_session")
    @patch("apps.accounts.otp_views.verify_pending")
    @patch("apps.accounts.otp_views.verification_context")
    def test_verified_login_uses_role_aware_default(self, context, verify, establish, landing):
        context.return_value = self.context
        request = self.request("post", {
            "action": "verify", "code": "123456", "next": "https://example.invalid/",
        })
        response = verify_login(request)
        establish.assert_called_once_with(request, verify.return_value)
        landing.assert_called_once_with()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/dashboard/")
