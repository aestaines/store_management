import re
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import User, BusinessEntityMembership, OTPChallenge
from .business_access import create_business_entity
from .otp_session import ASSURANCE_KEY
from .otp_preauth import KEY


@override_settings(
    APP_ENV="test",
    OTP_LOGIN_INTEGRATION_ENABLED=True,
    OTP_TEST_BYPASS=False,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class OTPLoginHTTPTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="otp-http", email="otp-http@example.com", password="test-password",
        )
        self.url = reverse("accounts:login")

    def submit(self, password="test-password"):
        return self.client.post(self.url, {
            "username": self.user.username, "password": password,
        }, REMOTE_ADDR="192.0.2.1")

    def test_optional_user_establishes_password_session(self):
        response = self.submit()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))
        self.assertEqual(self.client.session[ASSURANCE_KEY]["method"], "password_only")
        self.assertNotIn(KEY, self.client.session)

    def test_opted_in_user_remains_anonymous(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        response = self.submit()
        self.assertRedirects(response, reverse("accounts:otp_verify"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertIn(KEY, self.client.session)
        self.assertEqual(len(mail.outbox), 1)

    def test_superuser_requires_otp_even_when_preference_disabled(self):
        User.objects.filter(pk=self.user.pk).update(is_superuser=True, is_staff=True, otp_enabled=False)
        response = self.submit()
        self.assertRedirects(response, reverse("accounts:otp_verify"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(OTP_TEST_BYPASS=True)
    def test_development_bypass_has_distinct_assurance(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        response = self.submit()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session[ASSURANCE_KEY]["method"], "development_bypass")
        self.assertNotIn(KEY, self.client.session)

    def test_invalid_password_never_issues_challenge(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        response = self.submit("wrong-password")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertNotIn(KEY, self.client.session)
        self.assertFalse(getattr(mail, "outbox", []))

    @patch("apps.accounts.otp_login_start.request_code", return_value=None)
    def test_delivery_failure_does_not_authenticate(self, issue):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        response = self.submit()
        self.assertEqual(response.status_code, 200)
        issue.assert_called_once()
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertNotIn(KEY, self.client.session)


    def test_complete_otp_login_and_replay(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)
        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        verify_url = reverse("accounts:otp_verify")
        response = self.client.post(verify_url, {"action": "verify", "code": code},
                                    REMOTE_ADDR="192.0.2.1")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))
        self.assertEqual(self.client.session[ASSURANCE_KEY]["method"], "email_otp")
        self.assertNotIn(KEY, self.client.session)
        self.client.logout()
        self.client.post(verify_url, {"action": "verify", "code": code},
                         REMOTE_ADDR="192.0.2.1")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_cancel_pending_login(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)
        response = self.client.post(reverse("accounts:otp_verify"), {"action": "cancel"},
                                    REMOTE_ADDR="192.0.2.1")
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.assertNotIn(KEY, self.client.session)
        self.assertNotIn("_auth_user_id", self.client.session)


    def test_business_owner_requires_otp(self):
        create_business_entity(owner=self.user, code="OTP-HTTP-OWNER",
                               registered_name="OTP HTTP Owner")
        response = self.submit()
        self.assertRedirects(response, reverse("accounts:otp_verify"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertIn(KEY, self.client.session)
        self.assertEqual(len(mail.outbox), 1)

    def test_business_administrator_requires_otp(self):
        owner = User.objects.create_user(username="otp-http-owner", email="owner@example.com")
        business = create_business_entity(owner=owner, code="OTP-HTTP-ADMIN",
                                          registered_name="OTP HTTP Admin")
        BusinessEntityMembership.objects.create(
            user=self.user, business_entity=business, role="administrator",
        )
        response = self.submit()
        self.assertRedirects(response, reverse("accounts:otp_verify"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertIn(KEY, self.client.session)
        self.assertEqual(len(mail.outbox), 1)


    def test_wrong_code_keeps_user_anonymous(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)
        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        wrong = "000000" if code != "000000" else "111111"
        response = self.client.post(reverse("accounts:otp_verify"),
                                    {"action": "verify", "code": wrong},
                                    REMOTE_ADDR="192.0.2.1")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertIn(KEY, self.client.session)

    def test_expired_code_cannot_authenticate(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)
        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        challenge_id = self.client.session[KEY]["challenge_id"]
        OTPChallenge.objects.filter(pk=challenge_id).update(
            expires_at=timezone.now() - timedelta(seconds=1))
        self.client.post(reverse("accounts:otp_verify"),
                         {"action": "verify", "code": code},
                         REMOTE_ADDR="192.0.2.1")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_immediate_resend_does_not_replace_challenge(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)
        challenge_id = self.client.session[KEY]["challenge_id"]
        self.client.post(reverse("accounts:otp_verify"), {"action": "resend"},
                         REMOTE_ADDR="192.0.2.1")
        self.assertEqual(self.client.session[KEY]["challenge_id"], challenge_id)
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn("_auth_user_id", self.client.session)


    def test_resend_replaces_challenge_and_new_code_authenticates(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)
        previous_id = self.client.session[KEY]["challenge_id"]
        OTPChallenge.objects.filter(pk=previous_id).update(
            resend_after=timezone.now() - timedelta(seconds=1))
        verify_url = reverse("accounts:otp_verify")
        response = self.client.post(verify_url, {"action": "resend"},
                                    REMOTE_ADDR="192.0.2.1")
        self.assertRedirects(response, verify_url, fetch_redirect_response=False)
        replacement_id = self.client.session[KEY]["challenge_id"]
        self.assertNotEqual(previous_id, replacement_id)
        self.assertIsNotNone(OTPChallenge.objects.get(pk=previous_id).invalidated_at)
        self.assertEqual(len(mail.outbox), 2)
        self.assertNotIn("_auth_user_id", self.client.session)
        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        response = self.client.post(verify_url, {"action": "verify", "code": code},
                                    REMOTE_ADDR="192.0.2.1")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))
        self.assertEqual(self.client.session[ASSURANCE_KEY]["method"], "email_otp")
        self.assertNotIn(KEY, self.client.session)


    def test_missing_assurance_redirects_authenticated_request(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:profile"))
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_missing_assurance_rejects_authenticated_post(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("accounts:profile"), {})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_password_session_revoked_after_privilege_elevation(self):
        self.assertEqual(self.submit().status_code, 302)
        self.assertEqual(self.client.session[ASSURANCE_KEY]["method"], "password_only")
        User.objects.filter(pk=self.user.pk).update(is_staff=True)
        response = self.client.get(reverse("accounts:profile"))
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_expired_assurance_revokes_session(self):
        self.assertEqual(self.submit().status_code, 302)
        session = self.client.session
        record = session[ASSURANCE_KEY]
        record["verified_at"] = 0
        session[ASSURANCE_KEY] = record
        session.save()
        response = self.client.get(reverse("accounts:profile"))
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)


    def test_password_assurance_allows_profile_access(self):
        self.assertEqual(self.submit().status_code, 302)
        response = self.client.get(reverse("accounts:profile"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))

    def test_email_otp_assurance_allows_profile_access(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)
        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        self.assertEqual(self.client.post(reverse("accounts:otp_verify"),
                         {"action": "verify", "code": code},
                         REMOTE_ADDR="192.0.2.1").status_code, 302)
        response = self.client.get(reverse("accounts:profile"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.session[ASSURANCE_KEY]["method"], "email_otp")

    def test_development_bypass_session_requires_active_bypass(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        with self.settings(OTP_TEST_BYPASS=True):
            self.assertEqual(self.submit().status_code, 302)
            self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 200)
            self.assertEqual(self.client.session[ASSURANCE_KEY]["method"], "development_bypass")
        response = self.client.get(reverse("accounts:profile"))
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)


    def test_password_change_requires_fresh_authentication(self):
        self.assertEqual(self.submit().status_code, 302)
        new_password = "New-secure-password-482!"
        response = self.client.post(reverse("accounts:password_change"), {
            "old_password": "test-password",
            "new_password1": new_password,
            "new_password2": new_password,
        })
        self.assertRedirects(
            response, self.url, fetch_redirect_response=False
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertNotIn(ASSURANCE_KEY, self.client.session)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))
        response = self.client.get(reverse("accounts:profile"))
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.submit("test-password").status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.submit(new_password).status_code, 302)
        self.assertEqual(self.client.session[ASSURANCE_KEY]["method"], "password_only")

    def test_otp_session_revoked_after_password_replacement(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)
        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        self.assertEqual(self.client.post(reverse("accounts:otp_verify"),
                         {"action": "verify", "code": code},
                         REMOTE_ADDR="192.0.2.1").status_code, 302)
        self.user.set_password("Replacement-password-482!")
        self.user.save(update_fields=["password"])
        response = self.client.get(reverse("accounts:profile"))
        self.assertRedirects(response, f"{self.url}?next={reverse('accounts:profile')}",
                             fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        # Completed verification permits fresh authentication.
        self.assertRedirects(self.submit("Replacement-password-482!"),
                             reverse("accounts:otp_verify"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)


    def test_password_reset_revokes_otp_session_and_requires_otp_again(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.test import Client
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)
        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        self.assertEqual(self.client.post(reverse("accounts:otp_verify"),
                         {"action": "verify", "code": code},
                         REMOTE_ADDR="192.0.2.1").status_code, 302)
        self.user.refresh_from_db()
        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        token = default_token_generator.make_token(self.user)
        reset_client = Client()
        response = reset_client.get(reverse("accounts:password_reset_confirm",
                                            kwargs={"uidb64": uid, "token": token}))
        self.assertEqual(response.status_code, 302)
        reset_url = response.url
        new_password = "Reset-secure-password-482!"
        response = reset_client.post(reset_url, {
            "new_password1": new_password, "new_password2": new_password,
        })
        self.assertRedirects(response, reverse("accounts:password_reset_complete"),
                             fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))
        self.assertNotIn("_auth_user_id", reset_client.session)
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.submit().status_code, 200)
        OTPChallenge.objects.filter(user=self.user).update(
            resend_after=timezone.now() - timedelta(seconds=1))
        self.assertRedirects(self.submit(new_password), reverse("accounts:otp_verify"),
                             fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertIn(KEY, self.client.session)


    def test_enable_otp_from_password_session_requires_new_login(self):
        self.assertEqual(self.submit().status_code, 302)
        response = self.client.post(reverse("accounts:otp_preference"), {
            "enabled": "true", "current_password": "test-password",
        }, REMOTE_ADDR="192.0.2.1")
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.otp_enabled)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertRedirects(self.submit(), reverse("accounts:otp_verify"),
                             fetch_redirect_response=False)

    def test_enable_otp_rejects_wrong_current_password(self):
        self.assertEqual(self.submit().status_code, 302)
        response = self.client.post(reverse("accounts:otp_preference"), {
            "enabled": "true", "current_password": "incorrect-password",
        }, REMOTE_ADDR="192.0.2.1")
        self.assertRedirects(response, reverse("accounts:profile"),
                             fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertFalse(self.user.otp_enabled)
        self.assertEqual(self.client.session[ASSURANCE_KEY]["method"], "password_only")

    def test_direct_disable_preference_rejected_with_verified_session(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)
        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        self.assertEqual(self.client.post(reverse("accounts:otp_verify"),
                         {"action": "verify", "code": code},
                         REMOTE_ADDR="192.0.2.1").status_code, 302)
        response = self.client.post(reverse("accounts:otp_preference"), {
            "enabled": "false", "current_password": "test-password",
        }, REMOTE_ADDR="192.0.2.1")
        self.assertEqual(response.status_code, 403)
        self.user.refresh_from_db()
        self.assertTrue(self.user.otp_enabled)


    def test_optional_otp_disable_requires_fresh_verification(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)
        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        self.assertEqual(self.client.post(reverse("accounts:otp_verify"),
                         {"action": "verify", "code": code},
                         REMOTE_ADDR="192.0.2.1").status_code, 302)
        # Start fresh verification immediately after successful login.
        self.assertTrue(
            OTPChallenge.objects.filter(
                user=self.user,
                consumed_at__isnull=False,
                resend_after__gt=timezone.now(),
            ).exists()
        )
        response = self.client.post(reverse("accounts:otp_disable_start"),
                                    {"current_password": "test-password"},
                                    REMOTE_ADDR="192.0.2.1")
        self.assertRedirects(response, reverse("accounts:otp_disable_verify"),
                             fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.otp_enabled)
        fresh_code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        self.assertEqual(len(mail.outbox), 2)
        response = self.client.post(reverse("accounts:otp_disable_verify"),
                                    {"action": "verify", "code": fresh_code},
                                    REMOTE_ADDR="192.0.2.1")
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertFalse(self.user.otp_enabled)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.submit().status_code, 302)
        self.assertEqual(self.client.session[ASSURANCE_KEY]["method"], "password_only")


    def _login_for_disable_regression(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)
        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        response = self.client.post(
            reverse("accounts:otp_verify"),
            {"action": "verify", "code": code},
            REMOTE_ADDR="192.0.2.1",
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.client.session[ASSURANCE_KEY]["method"], "email_otp"
        )

    def test_disable_wrong_password_preserves_verified_session(self):
        self._login_for_disable_regression()
        session_key = self.client.session.session_key

        response = self.client.post(
            reverse("accounts:otp_disable_start"),
            {"current_password": "incorrect-password"},
            REMOTE_ADDR="192.0.2.1",
        )
        self.assertRedirects(
            response, reverse("accounts:profile"),
            fetch_redirect_response=False,
        )
        profile = self.client.get(reverse("accounts:profile"))
        self.assertContains(profile, "Your current password is incorrect.")
        self.user.refresh_from_db()
        self.assertTrue(self.user.otp_enabled)
        self.assertEqual(self.client.session.session_key, session_key)
        self.assertEqual(
            self.client.session[ASSURANCE_KEY]["method"], "email_otp"
        )
        self.assertEqual(len(mail.outbox), 1)

    def test_disable_delivery_failure_preserves_verified_session(self):
        from unittest.mock import patch

        self._login_for_disable_regression()
        session_key = self.client.session.session_key

        with patch(
            "apps.accounts.otp_stepup_start.request_code",
            return_value=None,
        ):
            response = self.client.post(
                reverse("accounts:otp_disable_start"),
                {"current_password": "test-password"},
                REMOTE_ADDR="192.0.2.1",
            )

        self.assertRedirects(
            response, reverse("accounts:profile"),
            fetch_redirect_response=False,
        )
        profile = self.client.get(reverse("accounts:profile"))
        self.assertContains(
            profile, "Unable to send a verification code."
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.otp_enabled)
        self.assertEqual(self.client.session.session_key, session_key)
        self.assertEqual(
            self.client.session[ASSURANCE_KEY]["method"], "email_otp"
        )
        self.assertNotIn(
            "otp_disable_stepup_v1", self.client.session
        )

    def test_disable_quota_failure_preserves_verified_session(self):
        from unittest.mock import patch

        self._login_for_disable_regression()

        with patch(
            "apps.accounts.otp_stepup_start.allow_request",
            return_value=False,
        ):
            response = self.client.post(
                reverse("accounts:otp_disable_start"),
                {"current_password": "test-password"},
                REMOTE_ADDR="192.0.2.1",
            )

        self.assertRedirects(
            response, reverse("accounts:profile"),
            fetch_redirect_response=False,
        )
        profile = self.client.get(reverse("accounts:profile"))
        self.assertContains(
            profile, "Too many security verification attempts."
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.otp_enabled)
        self.assertEqual(
            self.client.session[ASSURANCE_KEY]["method"], "email_otp"
        )
        self.assertEqual(len(mail.outbox), 1)

    def test_privileged_account_cannot_start_otp_disable(self):
        User.objects.filter(pk=self.user.pk).update(is_staff=True, otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)
        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        self.assertEqual(self.client.post(reverse("accounts:otp_verify"),
                         {"action": "verify", "code": code},
                         REMOTE_ADDR="192.0.2.1").status_code, 302)
        OTPChallenge.objects.filter(user=self.user).update(
            resend_after=timezone.now() - timedelta(seconds=1))
        response = self.client.post(reverse("accounts:otp_disable_start"),
                                    {"current_password": "test-password"},
                                    REMOTE_ADDR="192.0.2.1")
        self.assertEqual(response.status_code, 403)
        self.user.refresh_from_db()
        self.assertTrue(self.user.otp_enabled)
        self.assertEqual(len(mail.outbox), 1)



    def test_optional_profile_displays_enable_control(self):
        self.assertEqual(self.submit().status_code, 302)
        response = self.client.get(reverse("accounts:profile"))

        self.assertContains(response, "Enable OTP")
        self.assertContains(
            response,
            'action="%s"' % reverse("accounts:otp_preference"),
        )
        self.assertNotContains(
            response,
            'action="%s"' % reverse("accounts:otp_disable_start"),
        )

    def test_verified_optional_profile_displays_disable_control(self):
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(self.submit().status_code, 302)

        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        response = self.client.post(
            reverse("accounts:otp_verify"),
            {"action": "verify", "code": code},
            REMOTE_ADDR="192.0.2.1",
        )
        self.assertEqual(response.status_code, 302)

        response = self.client.get(reverse("accounts:profile"))
        self.assertContains(response, "Disable OTP")
        self.assertContains(
            response,
            'action="%s"' % reverse("accounts:otp_disable_start"),
        )
        self.assertNotContains(
            response,
            'action="%s"' % reverse("accounts:otp_preference"),
        )

    def test_privileged_profile_hides_preference_controls(self):
        User.objects.filter(pk=self.user.pk).update(is_staff=True)
        self.assertEqual(self.submit().status_code, 302)

        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()
        response = self.client.post(
            reverse("accounts:otp_verify"),
            {"action": "verify", "code": code},
            REMOTE_ADDR="192.0.2.1",
        )
        self.assertEqual(response.status_code, 302)

        response = self.client.get(reverse("accounts:profile"))
        self.assertContains(response, "This setting cannot be disabled.")
        self.assertNotContains(
            response,
            'action="%s"' % reverse("accounts:otp_preference"),
        )
        self.assertNotContains(
            response,
            'action="%s"' % reverse("accounts:otp_disable_start"),
        )

    @override_settings(OTP_TEST_BYPASS=True)
    def test_profile_displays_development_bypass_warning(self):
        self.assertEqual(self.submit().status_code, 302)
        response = self.client.get(reverse("accounts:profile"))

        self.assertContains(
            response,
            "Development OTP bypass is active.",
        )

    @override_settings(OTP_LOGIN_INTEGRATION_ENABLED=False)
    def test_staged_disabled_profile_hides_preference_controls(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:profile"))

        self.assertContains(response, "OTP sign-in is not active yet.")
        self.assertNotContains(
            response,
            'action="%s"' % reverse("accounts:otp_preference"),
        )
        self.assertNotContains(
            response,
            'action="%s"' % reverse("accounts:otp_disable_start"),
        )
    def test_profile_otp_switch_editable_for_optional_user(self):
        self.submit()
        response = self.client.get(reverse("accounts:profile"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "OTP Required in Login")
        self.assertContains(response, 'role="switch"')
        self.assertContains(response, 'data-saved="false"')
        self.assertContains(response, 'data-editable="true"')
        self.assertContains(response, "data-otp-confirmation")
        self.assertContains(response, "data-otp-cancel")
        self.assertContains(response, "js/otp_security.js")
        self.assertTrue(response.context["otp_security"]["can_change"])

    @override_settings(OTP_TEST_BYPASS=True)
    def test_profile_otp_switch_locked_for_opted_in_bypass_session(self):
        self.user.otp_enabled = True
        self.user.save(update_fields=["otp_enabled"])

        self.submit()
        response = self.client.get(reverse("accounts:profile"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "OTP Required in Login")
        self.assertContains(response, 'data-saved="true"')
        self.assertNotContains(response, 'data-editable="true"')
        self.assertNotContains(response, "data-otp-confirmation")
        self.assertNotContains(
            response,
            reverse("accounts:otp_disable_start"),
        )
        self.assertContains(
            response,
            "Sign in with email verification before requesting to disable OTP.",
        )
        self.assertFalse(response.context["otp_security"]["can_change"])

    @override_settings(OTP_TEST_BYPASS=True)
    def test_profile_otp_switch_locked_for_privileged_user(self):
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])

        self.submit()
        response = self.client.get(reverse("accounts:profile"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-saved="true"')
        self.assertNotContains(response, 'data-editable="true"')
        self.assertNotContains(response, "data-otp-confirmation")
        self.assertContains(response, "This setting cannot be disabled.")
        self.assertTrue(response.context["otp_security"]["mandatory"])
        self.assertFalse(response.context["otp_security"]["can_change"])

    @override_settings(OTP_LOGIN_INTEGRATION_ENABLED=False)
    def test_profile_otp_switch_locked_when_enforcement_is_staged(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:profile"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "OTP Required in Login")
        self.assertNotContains(response, 'data-editable="true"')
        self.assertNotContains(response, "data-otp-confirmation")
        self.assertContains(response, "OTP sign-in is not active yet.")
        self.assertFalse(response.context["otp_security"]["can_change"])

    def test_admin_login_redirects_to_centralized_login(self):
        response = self.client.get(reverse("admin:login"))

        self.assertRedirects(
            response,
            reverse("accounts:login"),
            fetch_redirect_response=False,
        )

    def test_admin_login_post_does_not_create_authenticated_session(self):
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])

        response = self.client.post(
            reverse("admin:login"),
            {
                "username": self.user.username,
                "password": "test-password",
            },
        )

        self.assertRedirects(
            response,
            reverse("accounts:login"),
            fetch_redirect_response=False,
        )
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_admin_login_does_not_forward_untrusted_redirect(self):
        response = self.client.get(
            reverse("admin:login"),
            {"next": "https://example.invalid/"},
        )

        self.assertRedirects(
            response,
            reverse("accounts:login"),
            fetch_redirect_response=False,
        )

    def test_admin_access_after_verified_centralized_login(self):
        self.user.is_staff = True
        self.user.is_superuser = True
        self.user.save(update_fields=["is_staff", "is_superuser"])

        self.submit()

        self.assertNotIn("_auth_user_id", self.client.session)

        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()

        response = self.client.post(
            reverse("accounts:otp_verify"),
            {"action": "verify", "code": code},
            REMOTE_ADDR="192.0.2.1",
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.client.session.get("_auth_user_id"),
            str(self.user.pk),
        )

        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 200)

    def test_regular_user_cannot_access_django_admin(self):
        self.submit()

        self.assertEqual(
            self.client.session.get("_auth_user_id"),
            str(self.user.pk),
        )

        response = self.client.get(reverse("admin:index"))

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            response.url.startswith(reverse("admin:login"))
        )

    def test_password_change_terminates_all_devices(self):
        from django.test import Client
        from django.contrib.sessions.models import Session
        from apps.accounts.models import UserSession

        other = Client()
        other.post(self.url, {
            "username": self.user.username,
            "password": "test-password",
        }, REMOTE_ADDR="192.0.2.2")

        self.assertEqual(self.submit().status_code, 302)
        self.assertEqual(
            other.session.get("_auth_user_id"), str(self.user.pk)
        )
        self.assertEqual(
            self.client.session.get("_auth_user_id"), str(self.user.pk)
        )

        other_key = other.session.session_key
        current_key = self.client.session.session_key

        new_password = "New-secure-password-482!"

        response = self.client.post(
            reverse("accounts:password_change"),
            {
                "old_password": "test-password",
                "new_password1": new_password,
                "new_password2": new_password,
            },
        )

        self.assertRedirects(
            response, self.url, fetch_redirect_response=False
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertNotIn(ASSURANCE_KEY, self.client.session)

        self.assertFalse(
            Session.objects.filter(
                session_key__in=[other_key, current_key]
            ).exists()
        )
        self.assertFalse(
            UserSession.objects.filter(user=self.user).exists()
        )

        self.assertEqual(
            other.get(reverse("accounts:profile")).status_code, 302
        )
        self.assertNotIn("_auth_user_id", other.session)

    def test_privileged_password_change_requires_otp_again(self):
        User.objects.filter(pk=self.user.pk).update(
            is_staff=True, is_superuser=True
        )

        self.assertRedirects(
            self.submit(),
            reverse("accounts:otp_verify"),
            fetch_redirect_response=False,
        )

        code = re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()

        response = self.client.post(
            reverse("accounts:otp_verify"),
            {"action": "verify", "code": code},
            REMOTE_ADDR="192.0.2.1",
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.client.session[ASSURANCE_KEY]["method"], "email_otp"
        )

        new_password = "New-secure-password-482!"

        response = self.client.post(
            reverse("accounts:password_change"),
            {
                "old_password": "test-password",
                "new_password1": new_password,
                "new_password2": new_password,
            },
        )

        self.assertRedirects(
            response, self.url, fetch_redirect_response=False
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertNotIn(ASSURANCE_KEY, self.client.session)

        self.assertEqual(self.submit("test-password").status_code, 200)

        OTPChallenge.objects.filter(user=self.user).update(
            resend_after=timezone.now() - timedelta(seconds=1)
        )

        self.assertRedirects(
            self.submit(new_password),
            reverse("accounts:otp_verify"),
            fetch_redirect_response=False,
        )
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_wrong_current_password_preserves_authenticated_session(self):
        self.assertEqual(self.submit().status_code, 302)

        response = self.client.post(
            reverse("accounts:password_change"),
            {
                "old_password": "incorrect-password",
                "new_password1": "New-secure-password-482!",
                "new_password2": "New-secure-password-482!",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.client.session.get("_auth_user_id"), str(self.user.pk)
        )
        self.assertEqual(
            self.client.session[ASSURANCE_KEY]["method"], "password_only"
        )

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("test-password"))

    def test_password_change_displays_security_notice(self):
        self.assertEqual(self.submit().status_code, 302)

        response = self.client.get(
            reverse("accounts:password_change")
        )

        self.assertContains(response, "Security notice")
        self.assertTrue(
            response.context["password_change_requires_reauthentication"]
        )

    @override_settings(OTP_LOGIN_INTEGRATION_ENABLED=False)
    def test_staged_password_change_hides_security_notice(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("accounts:password_change")
        )

        self.assertNotContains(response, "Security notice")
        self.assertFalse(
            response.context["password_change_requires_reauthentication"]
        )

    @override_settings(OTP_TEST_BYPASS=True)
    def test_admin_password_change_uses_centralized_view(self):
        self.user.is_staff = True
        self.user.is_superuser = True
        self.user.save(update_fields=["is_staff", "is_superuser"])

        self.assertEqual(self.submit().status_code, 302)

        response = self.client.get(
            reverse("admin:password_change")
        )

        self.assertRedirects(
            response,
            reverse("accounts:password_change"),
            fetch_redirect_response=False,
        )

    @override_settings(OTP_TEST_BYPASS=True)
    def test_admin_password_change_post_cannot_change_password(self):
        self.user.is_staff = True
        self.user.is_superuser = True
        self.user.save(update_fields=["is_staff", "is_superuser"])

        self.assertEqual(self.submit().status_code, 302)

        response = self.client.post(
            reverse("admin:password_change"),
            {
                "old_password": "test-password",
                "new_password1": "New-secure-password-482!",
                "new_password2": "New-secure-password-482!",
            },
        )

        self.assertRedirects(
            response,
            reverse("accounts:password_change"),
            fetch_redirect_response=False,
        )

        self.user.refresh_from_db()
        self.assertTrue(
            self.user.check_password("test-password")
        )
        self.assertFalse(
            self.user.check_password("New-secure-password-482!")
        )

    def test_anonymous_admin_password_change_requires_login(self):
        response = self.client.get(
            reverse("admin:password_change")
        )

        self.assertRedirects(
            response,
            reverse("accounts:password_change"),
            fetch_redirect_response=False,
        )

        response = self.client.get(response.url)

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(self.url))
        self.assertNotIn("_auth_user_id", self.client.session)


    def complete_recovery_for_security_test(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.test import Client
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        self.user.refresh_from_db()

        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        token = default_token_generator.make_token(self.user)

        original_url = reverse(
            "accounts:password_reset_confirm",
            kwargs={"uidb64": uid, "token": token},
        )

        recovery_client = Client()

        response = recovery_client.get(original_url)
        self.assertEqual(response.status_code, 302)

        reset_url = response.url
        new_password = "Quartz!Mountain#9637"

        response = recovery_client.post(
            reset_url,
            {
                "new_password1": new_password,
                "new_password2": new_password,
            },
        )

        self.assertRedirects(
            response,
            reverse("accounts:password_reset_complete"),
            fetch_redirect_response=False,
        )

        self.assertNotIn(
            "_auth_user_id", recovery_client.session
        )

        self.assertNotIn(
            ASSURANCE_KEY, recovery_client.session
        )

        self.user.refresh_from_db()

        self.assertTrue(
            self.user.check_password(new_password)
        )

        self.assertFalse(
            self.user.check_password("test-password")
        )

        self.assertFalse(
            default_token_generator.check_token(
                self.user, token
            )
        )

        replay_client = Client()
        response = replay_client.get(original_url)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["validlink"])

        self.assertNotIn(
            "_auth_user_id", replay_client.session
        )

        return new_password

    def test_recovery_superuser_requires_mandatory_otp(self):
        User.objects.filter(pk=self.user.pk).update(
            is_superuser=True,
            is_staff=True,
            otp_enabled=False,
        )

        password = self.complete_recovery_for_security_test()

        self.assertFalse(self.user.otp_enabled)

        self.assertRedirects(
            self.submit(password),
            reverse("accounts:otp_verify"),
            fetch_redirect_response=False,
        )

        self.assertNotIn(
            "_auth_user_id", self.client.session
        )

    def test_recovery_owner_requires_mandatory_otp(self):
        create_business_entity(
            owner=self.user,
            code="RECOVERY-OWNER",
            registered_name="Recovery Test Business",
        )

        password = self.complete_recovery_for_security_test()

        self.assertFalse(self.user.otp_enabled)

        self.assertRedirects(
            self.submit(password),
            reverse("accounts:otp_verify"),
            fetch_redirect_response=False,
        )

        self.assertNotIn(
            "_auth_user_id", self.client.session
        )

    def test_recovery_optional_user_preserves_disabled_otp(self):
        password = self.complete_recovery_for_security_test()

        self.assertFalse(self.user.otp_enabled)

        response = self.submit(password)

        self.assertEqual(response.status_code, 302)

        self.assertEqual(
            self.client.session.get("_auth_user_id"),
            str(self.user.pk),
        )

        self.assertEqual(
            self.client.session[ASSURANCE_KEY]["method"],
            "password_only",
        )

        self.assertEqual(
            self.client.get(
                reverse("accounts:profile")
            ).status_code,
            200,
        )

    def test_recovery_optional_user_preserves_enabled_otp(self):
        User.objects.filter(pk=self.user.pk).update(
            otp_enabled=True,
        )

        password = self.complete_recovery_for_security_test()

        self.assertTrue(self.user.otp_enabled)

        self.assertRedirects(
            self.submit(password),
            reverse("accounts:otp_verify"),
            fetch_redirect_response=False,
        )

        self.assertNotIn(
            "_auth_user_id", self.client.session
        )


    def test_recovery_administrator_requires_mandatory_otp(self):
        owner = User.objects.create_user(
            username="recovery-business-owner",
            email="recovery-owner@example.test",
        )

        business = create_business_entity(
            owner=owner,
            code="RECOVERY-ADMIN",
            registered_name="Recovery Administrator Business",
        )

        BusinessEntityMembership.objects.create(
            user=self.user,
            business_entity=business,
            role="administrator",
        )

        User.objects.filter(pk=self.user.pk).update(
            otp_enabled=False,
        )

        password = self.complete_recovery_for_security_test()

        self.assertFalse(self.user.otp_enabled)

        self.assertRedirects(
            self.submit(password),
            reverse("accounts:otp_verify"),
            fetch_redirect_response=False,
        )

        self.assertNotIn(
            "_auth_user_id", self.client.session
        )

        self.assertIn(KEY, self.client.session)

        self.assertEqual(
            mail.outbox[-1].to,
            [self.user.email],
        )

        code = re.search(
            r"\b[0-9]{6}\b",
            mail.outbox[-1].body,
        ).group()

        response = self.client.post(
            reverse("accounts:otp_verify"),
            {"action": "verify", "code": code},
            REMOTE_ADDR="192.0.2.1",
        )

        self.assertEqual(response.status_code, 302)

        self.assertEqual(
            self.client.session.get("_auth_user_id"),
            str(self.user.pk),
        )

        self.assertEqual(
            self.client.session[ASSURANCE_KEY]["method"],
            "email_otp",
        )

        self.assertEqual(
            self.client.get(
                reverse("accounts:profile")
            ).status_code,
            200,
        )
