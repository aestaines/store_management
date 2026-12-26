from unittest.mock import Mock, patch

from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import reverse

from .otp_assurance_middleware import OTPAssuranceMiddleware


@override_settings(OTP_LOGIN_INTEGRATION_ENABLED=True)
class OTPAssuranceMiddlewareTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.downstream = Mock(return_value=HttpResponse("ok"))
        self.middleware = OTPAssuranceMiddleware(self.downstream)

    def request(self, method="get"):
        request = getattr(self.factory, method)("/protected/")
        request.user = Mock(is_authenticated=True)
        return request

    @patch("apps.accounts.otp_assurance_middleware.session_assurance")
    def test_anonymous_requests_pass_through(self, assurance):
        request = self.request()
        request.user = AnonymousUser()
        self.assertEqual(self.middleware(request).status_code, 200)
        assurance.assert_not_called()
        self.downstream.assert_called_once_with(request)

    @patch("apps.accounts.otp_assurance_middleware.logout")
    @patch("apps.accounts.otp_assurance_middleware.session_assurance")
    def test_recognized_assurance_passes(self, assurance, logout):
        for method in ("email_otp", "password_only", "development_bypass"):
            with self.subTest(method=method):
                assurance.return_value = method
                request = self.request()
                self.downstream.reset_mock()
                self.assertEqual(self.middleware(request).status_code, 200)
                self.downstream.assert_called_once_with(request)
        logout.assert_not_called()

    @patch("apps.accounts.otp_assurance_middleware.logout")
    @patch("apps.accounts.otp_assurance_middleware.session_assurance", return_value=None)
    def test_invalid_safe_request_redirects(self, assurance, logout):
        for method in ("get", "head"):
            with self.subTest(method=method):
                request = self.request(method)
                logout.reset_mock()
                response = self.middleware(request)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, reverse("accounts:login"))
                self.assertIn("no-store", response["Cache-Control"])
                logout.assert_called_once_with(request)
        self.downstream.assert_not_called()

    @patch("apps.accounts.otp_assurance_middleware.logout")
    @patch("apps.accounts.otp_assurance_middleware.session_assurance", return_value=None)
    def test_invalid_unsafe_request_never_reaches_view(self, assurance, logout):
        for method in ("post", "put", "patch", "delete"):
            with self.subTest(method=method):
                request = self.request(method)
                logout.reset_mock()
                response = self.middleware(request)
                self.assertEqual(response.status_code, 403)
                self.assertIn("no-store", response["Cache-Control"])
                logout.assert_called_once_with(request)
        self.downstream.assert_not_called()


    @override_settings(OTP_LOGIN_INTEGRATION_ENABLED=False)
    @patch("apps.accounts.otp_assurance_middleware.session_assurance")
    def test_staged_disabled_switch_passes_without_assurance_check(self, assurance):
        request = self.request()
        self.assertEqual(self.middleware(request).status_code, 200)
        assurance.assert_not_called()
        self.downstream.assert_called_once_with(request)
