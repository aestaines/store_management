from unittest.mock import patch

from django.test import RequestFactory, TestCase

from .models import User
from .secure_login_form import SecureLoginForm


class SecureLoginFormTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="secure-login", email="secure@example.com", password="test-password"
        )

    def form(self, username="secure-login", password="test-password", ip="192.0.2.1"):
        request = RequestFactory().post("/login/", REMOTE_ADDR=ip)
        return SecureLoginForm(request=request, data={"username": username, "password": password})

    def test_valid_credentials_within_quota(self):
        form = self.form()
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.get_user(), self.user)

    def test_denied_quota_never_authenticates(self):
        with patch("apps.accounts.secure_login_form.allow_password_attempt", return_value=False):
            with patch("django.contrib.auth.forms.authenticate") as authenticate:
                form = self.form()
                self.assertFalse(form.is_valid())
                authenticate.assert_not_called()
        self.assertEqual(form.non_field_errors().as_data()[0].code, "login_unavailable")

    def test_invalid_ip_never_authenticates(self):
        with patch("django.contrib.auth.forms.authenticate") as authenticate:
            self.assertFalse(self.form(ip="invalid").is_valid())
            authenticate.assert_not_called()

    def test_wrong_password_exhausts_quota(self):
        for _ in range(10):
            self.assertFalse(self.form(password="incorrect").is_valid())
        with patch("django.contrib.auth.forms.authenticate") as authenticate:
            self.assertFalse(self.form().is_valid())
            authenticate.assert_not_called()

    def test_unknown_identifier_also_throttled(self):
        for _ in range(10):
            self.assertFalse(self.form(username="unknown").is_valid())
        form = self.form(username="unknown")
        self.assertFalse(form.is_valid())
        self.assertEqual(form.non_field_errors().as_data()[0].code, "login_unavailable")
