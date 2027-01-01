"""Regression tests for shared ERP authentication helpers."""

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.test import TransactionTestCase, override_settings
from django.urls import reverse

from apps.accounts.otp_session import ASSURANCE_KEY
from apps.core.testing import AuthenticatedERPClient, PASSWORD


User = get_user_model()


@override_settings(
    APP_ENV="test",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    OTP_LOGIN_INTEGRATION_ENABLED=True,
    OTP_TEST_BYPASS=False,
)
class AuthenticatedERPClientTests(TransactionTestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="erp-test-user",
            email="erp-test-user@example.test",
            password=PASSWORD,
        )

        self.admin = User.objects.create_superuser(
            username="erp-test-admin",
            email="erp-test-admin@example.test",
            password=PASSWORD,
        )

        self.erp_client = AuthenticatedERPClient()

    def test_optional_user_password_authentication(self):
        self.erp_client.sign_in(self.user)

        self.assertEqual(
            self.erp_client.session["_auth_user_id"],
            str(self.user.pk),
        )

        self.assertEqual(
            self.erp_client.session[ASSURANCE_KEY]["method"],
            "password_only",
        )

        self.assertEqual(
            self.erp_client.get(
                reverse("accounts:profile")
            ).status_code,
            200,
        )

    def test_privileged_user_otp_authentication(self):
        self.erp_client.sign_in(self.admin)

        self.assertEqual(
            self.erp_client.session["_auth_user_id"],
            str(self.admin.pk),
        )

        self.assertEqual(
            self.erp_client.session[ASSURANCE_KEY]["method"],
            "email_otp",
        )

        self.assertEqual(
            self.erp_client.get(
                reverse("accounts:profile")
            ).status_code,
            200,
        )

    def test_optional_user_with_otp_enabled(self):
        User.objects.filter(pk=self.user.pk).update(
            otp_enabled=True,
        )

        self.erp_client.sign_in(self.user)

        self.assertEqual(
            self.erp_client.session[ASSURANCE_KEY]["method"],
            "email_otp",
        )

    def test_wrong_password_is_rejected(self):
        with self.assertRaises(AssertionError):
            self.erp_client.sign_in(
                self.user,
                password="incorrect-password",
            )

        self.assertNotIn(
            "_auth_user_id",
            self.erp_client.session,
        )

    @override_settings(APP_ENV="production")
    def test_helper_rejects_production_environment(self):
        with self.assertRaises(ImproperlyConfigured):
            self.erp_client.sign_in(self.admin)

    @override_settings(OTP_TEST_BYPASS=True)
    def test_helper_rejects_otp_bypass(self):
        with self.assertRaises(ImproperlyConfigured):
            self.erp_client.sign_in(self.admin)

    @override_settings(OTP_LOGIN_INTEGRATION_ENABLED=False)
    def test_helper_requires_centralized_authentication(self):
        with self.assertRaises(ImproperlyConfigured):
            self.erp_client.sign_in(self.admin)

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend"
    )
    def test_helper_rejects_real_email_transport(self):
        with self.assertRaises(ImproperlyConfigured):
            self.erp_client.sign_in(self.admin)
