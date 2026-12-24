from unittest.mock import Mock, patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse

from .otp_preference_views import change_preference


class OTPPreferenceControllerTests(SimpleTestCase):
    def setUp(self):
        throttle = patch("apps.accounts.otp_preference_views.allow_request", return_value=True, create=True)
        self.throttle = throttle.start()
        self.addCleanup(throttle.stop)

    def request(self, enabled="true"):
        request = RequestFactory().post("/security/", {
            "enabled": enabled, "current_password": "test-password",
        })
        request.user = Mock(is_authenticated=True, pk=1)
        request._dont_enforce_csrf_checks = True
        return request

    @patch("apps.accounts.otp_preference_views.update_otp_preference")
    @patch("apps.accounts.otp_preference_views.session_assurance", return_value=None)
    def test_missing_assurance_denied(self, assurance, update):
        with self.assertRaises(PermissionDenied):
            change_preference(self.request())
        update.assert_not_called()

    @patch("apps.accounts.otp_preference_views.update_otp_preference")
    @patch("apps.accounts.otp_preference_views.session_assurance")
    def test_direct_disable_denied_for_all_assurance_methods(self, assurance, update):
        for method in ("password_only", "development_bypass", "email_otp", None):
            with self.subTest(method=method):
                assurance.return_value = method
                with self.assertRaises(PermissionDenied):
                    change_preference(self.request("false"))
        update.assert_not_called()

    @patch("apps.accounts.otp_preference_views.logout")
    @patch("apps.accounts.otp_preference_views.update_otp_preference", return_value=True)
    @patch("apps.accounts.otp_preference_views.session_assurance", return_value="email_otp")
    def test_changed_preference_logs_out_current_browser(self, assurance, update, logout):
        request = self.request("true")
        response = change_preference(request)
        update.assert_called_once_with(actor=request.user, enabled=True, current_password="test-password")
        logout.assert_called_once_with(request)
        self.assertEqual(response.url, reverse("accounts:login"))

    @patch("apps.accounts.otp_preference_views.logout")
    @patch("apps.accounts.otp_preference_views.update_otp_preference", return_value=False)
    @patch("apps.accounts.otp_preference_views.session_assurance", return_value="password_only")
    def test_unchanged_preference_preserves_session(self, assurance, update, logout):
        request = self.request()
        response = change_preference(request)
        update.assert_called_once_with(actor=request.user, enabled=True, current_password="test-password")
        logout.assert_not_called()
        self.assertEqual(response.url, reverse("accounts:profile"))

    @patch("apps.accounts.otp_preference_views.messages.error")
    @patch("apps.accounts.otp_preference_views.update_otp_preference", side_effect=ValidationError("bad password"))
    @patch("apps.accounts.otp_preference_views.session_assurance", return_value="password_only")
    def test_invalid_password_returns_generic_error(self, assurance, update, error):
        response = change_preference(self.request())
        self.assertEqual(response.url, reverse("accounts:profile"))
        error.assert_called_once()

    @patch("apps.accounts.otp_preference_views.update_otp_preference")
    def test_invalid_value_denied(self, update):
        with self.assertRaises(PermissionDenied):
            change_preference(self.request("invalid"))
        update.assert_not_called()

    def test_csrf_required(self):
        request = self.request()
        request._dont_enforce_csrf_checks = False
        self.assertEqual(change_preference(request).status_code, 403)

    @patch("apps.accounts.otp_preference_views.update_otp_preference")
    @patch("apps.accounts.otp_preference_views.session_assurance", return_value="password_only")
    def test_exhausted_quota_rejects_before_password_validation(self, assurance, update):
        self.throttle.return_value = False
        request = self.request()
        with self.assertRaises(PermissionDenied):
            change_preference(request)
        self.throttle.assert_called_once_with(action="preference", user_id=1, client_ip="127.0.0.1")
        update.assert_not_called()

    @patch("apps.accounts.otp_preference_views.update_otp_preference")
    @patch("apps.accounts.otp_preference_views.session_assurance", return_value="password_only")
    def test_missing_client_ip_fails_closed(self, assurance, update):
        request = self.request()
        request.META.pop("REMOTE_ADDR", None)
        request.META["HTTP_X_FORWARDED_FOR"] = "192.0.2.1"
        with self.assertRaises(PermissionDenied):
            change_preference(request)
        self.throttle.assert_not_called()
        update.assert_not_called()
