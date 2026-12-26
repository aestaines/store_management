from django.test import TestCase, override_settings
from django.urls import reverse

from .models import User


class OTPProfileTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="otp-profile", email="otp-profile@example.test")
        self.client.force_login(self.user)
        self.url = reverse("accounts:profile")

    @override_settings(OTP_TEST_BYPASS=False)
    def test_optional_status_reflects_saved_preference(self):
        for enabled in (False, True):
            User.objects.filter(pk=self.user.pk).update(otp_enabled=enabled)
            response = self.client.get(self.url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["otp_security"], {
                "mandatory": False, "enabled": enabled, "bypass": False,
                "enforcement_ready": False,
                "can_change": False,
            })
            self.assertContains(response, "OTP Required in Login")
            self.assertContains(response, 'role="switch"')
            self.assertContains(response, "data-otp-switch")
            self.assertContains(
                response,
                f'data-saved="{str(enabled).lower()}"',
            )
            self.assertContains(response, "OTP sign-in is not active yet")

    @override_settings(OTP_TEST_BYPASS=False)
    def test_privileged_status_is_mandatory(self):
        User.objects.filter(pk=self.user.pk).update(is_superuser=True, is_staff=True)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["otp_security"]["mandatory"])
        self.assertContains(response, "This setting cannot be disabled.")

    @override_settings(OTP_TEST_BYPASS=True)
    def test_bypass_warning(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Development OTP bypass is active.")

    def test_anonymous_profile_is_not_accessible(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
