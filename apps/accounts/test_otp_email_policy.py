from django.test import SimpleTestCase, override_settings

from .otp_email_policy import otp_email_transport_allowed, SMTP_BACKEND, TEST_BACKEND


class OTPEmailPolicyTests(SimpleTestCase):
    def test_smtp_allowed(self):
        for env in ("production", "development", "test"):
            with self.settings(APP_ENV=env, EMAIL_BACKEND=SMTP_BACKEND):
                self.assertTrue(otp_email_transport_allowed())

    def test_memory_backend_only_in_test(self):
        for env in ("production", "development", "test", "unknown"):
            with self.settings(APP_ENV=env, EMAIL_BACKEND=TEST_BACKEND):
                self.assertEqual(otp_email_transport_allowed(), env == "test")

    def test_non_delivery_backends_denied(self):
        for env in ("production", "development", "test"):
            for backend in ("console", "dummy", "filebased"):
                with self.settings(APP_ENV=env, EMAIL_BACKEND=f"django.core.mail.backends.{backend}.EmailBackend"):
                    self.assertFalse(otp_email_transport_allowed())

    @override_settings(APP_ENV="production", EMAIL_BACKEND="custom.EmailBackend", DEBUG=True)
    def test_unreviewed_backend_denied_even_with_debug(self):
        self.assertFalse(otp_email_transport_allowed())
