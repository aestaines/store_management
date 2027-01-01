from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.stores.models import Store
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.staff_branch_access import assign_staff_branch
from apps.accounts.models import PersonnelTemporaryCredential
from apps.accounts.personnel_assisted import issue_temporary_credential


class AssistedCredentialTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user(username="owner", email="owner@example.test")
        self.other = U.objects.create_user(username="other", email="other@example.test")
        self.entity = create_business_entity(owner=self.owner, code="A", registered_name="A")
        self.branch = Store.objects.create(name="Main", code="A1", business_entity=self.entity)
        self.member = provision_staff_account(actor=self.owner, business_entity=self.entity,
            username="worker", email="worker@example.test", role="Cashier", employee_id="E1")

    def test_readiness_and_authority(self):
        with self.assertRaises(PermissionDenied):
            issue_temporary_credential(actor=self.other, membership=self.member)
        with self.assertRaises(ValidationError):
            issue_temporary_credential(actor=self.owner, membership=self.member)
        self.assertFalse(PersonnelTemporaryCredential.objects.exists())

    def test_issue_hash_only_and_no_login(self):
        assign_staff_branch(actor=self.owner, business_entity=self.entity,
            user=self.member.user, store=self.branch)
        secret = issue_temporary_credential(actor=self.owner, membership=self.member)
        record = PersonnelTemporaryCredential.objects.get(membership=self.member)
        self.assertNotEqual(record.password_hash, secret)
        self.assertTrue(check_password(secret, record.password_hash))
        self.member.refresh_from_db()
        self.assertFalse(self.member.is_active)
        self.assertFalse(self.member.user.is_active)
        self.assertFalse(self.member.user.has_usable_password())
        with self.assertRaises(ValidationError):
            issue_temporary_credential(actor=self.owner, membership=self.member)


    def test_completion_and_replay(self):
        from apps.accounts.personnel_assisted import complete_assisted_setup
        from apps.accounts.personnel_invitations import issue_personnel_invitation
        assign_staff_branch(actor=self.owner, business_entity=self.entity,
            user=self.member.user, store=self.branch)
        secret = issue_temporary_credential(actor=self.owner, membership=self.member)
        with self.assertRaises(ValidationError):
            issue_personnel_invitation(actor=self.owner, membership=self.member)
        with self.assertRaises(ValidationError):
            complete_assisted_setup(membership=self.member, secret=secret,
                password=secret, confirmation=secret)
        user = complete_assisted_setup(membership=self.member, secret=secret,
            password="Permanent-example!42", confirmation="Permanent-example!42")
        self.assertTrue(user.is_active)
        self.assertTrue(user.check_password("Permanent-example!42"))
        self.member.refresh_from_db()
        self.assertTrue(self.member.restricted_login)
        self.assertEqual(self.member.lifecycle_status, "active")
        self.assertFalse(PersonnelTemporaryCredential.objects.exists())
        with self.assertRaises(ValidationError):
            complete_assisted_setup(membership=self.member, secret=secret,
                password="Permanent-example!42", confirmation="Permanent-example!42")


    def test_cancel_reissue_and_public_setup(self):
        from django.urls import reverse
        from apps.accounts.personnel_assisted import cancel_temporary_credential
        assign_staff_branch(actor=self.owner, business_entity=self.entity,
            user=self.member.user, store=self.branch)
        old = issue_temporary_credential(actor=self.owner, membership=self.member)
        self.assertTrue(cancel_temporary_credential(actor=self.owner, membership=self.member))
        secret = issue_temporary_credential(actor=self.owner, membership=self.member)
        url = reverse("accounts:accept_assisted")
        data = {"username": self.member.user.username, "code": old,
                "password": "Permanent-example!42", "confirmation": "Permanent-example!42"}
        self.assertEqual(self.client.post(url, data).status_code, 400)
        data["code"] = secret
        self.assertRedirects(self.client.post(url, data), reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)


    def test_expired_credential_does_not_activate(self):
        from django.utils import timezone
        from datetime import timedelta
        from apps.accounts.personnel_assisted import complete_assisted_setup
        assign_staff_branch(actor=self.owner, business_entity=self.entity,
            user=self.member.user, store=self.branch)
        secret = issue_temporary_credential(actor=self.owner, membership=self.member)
        PersonnelTemporaryCredential.objects.filter(membership=self.member).update(
            expires_at=timezone.now() - timedelta(seconds=1))
        with self.assertRaises(ValidationError):
            complete_assisted_setup(membership=self.member, secret=secret,
                password="Permanent-example!42", confirmation="Permanent-example!42")
        self.member.refresh_from_db()
        self.assertFalse(self.member.user.is_active)

    def test_management_secret_response_and_csrf(self):
        from django.urls import reverse
        from django.test import Client
        assign_staff_branch(actor=self.owner, business_entity=self.entity,
            user=self.member.user, store=self.branch)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        url = reverse("accounts:personnel_invitation", args=[self.member.pk])
        self.assertEqual(client.post(url, {"action": "assisted_issue"}).status_code, 403)
        self.assertEqual(client.get(url).status_code, 200)
        response = client.post(url, {"action": "assisted_issue",
            "csrfmiddlewaretoken": client.cookies["csrftoken"].value})
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        secret = response.context["secret"]
        self.assertNotContains(client.get(url), secret)

    def test_assisted_activation_then_centralized_password_login(self):
        from django.test import override_settings
        from django.urls import reverse

        with override_settings(
            APP_ENV="test",
            OTP_LOGIN_INTEGRATION_ENABLED=True,
            OTP_TEST_BYPASS=False,
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        ):
            assign_staff_branch(
                actor=self.owner,
                business_entity=self.entity,
                user=self.member.user,
                store=self.branch,
            )

            secret = issue_temporary_credential(
                actor=self.owner,
                membership=self.member,
            )

            password = "Permanent-example!42"

            response = self.client.post(
                reverse("accounts:accept_assisted"),
                {
                    "username": self.member.user.username,
                    "code": secret,
                    "password": password,
                    "confirmation": password,
                },
                REMOTE_ADDR="192.0.2.33",
            )

            self.assertRedirects(
                response,
                reverse("accounts:login"),
                fetch_redirect_response=False,
            )

            self.assertNotIn("_auth_user_id", self.client.session)

            self.member.user.refresh_from_db()
            self.assertTrue(self.member.user.is_active)
            self.assertFalse(self.member.user.otp_enabled)

            response = self.client.post(
                reverse("accounts:login"),
                {
                    "username": self.member.user.username,
                    "password": password,
                },
                REMOTE_ADDR="192.0.2.33",
            )

            self.assertEqual(response.status_code, 302)
            self.assertEqual(
                self.client.session.get("_auth_user_id"),
                str(self.member.user.pk),
            )

            self.assertEqual(
                self.client.get(reverse("accounts:profile")).status_code,
                200,
            )

    def test_temporary_credential_cannot_authenticate_via_erp_login(self):
        from django.test import override_settings
        from django.urls import reverse

        with override_settings(
            APP_ENV="test",
            OTP_LOGIN_INTEGRATION_ENABLED=True,
            OTP_TEST_BYPASS=False,
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        ):
            assign_staff_branch(
                actor=self.owner,
                business_entity=self.entity,
                user=self.member.user,
                store=self.branch,
            )

            secret = issue_temporary_credential(
                actor=self.owner,
                membership=self.member,
            )

            response = self.client.post(
                reverse("accounts:login"),
                {
                    "username": self.member.user.username,
                    "password": secret,
                },
                REMOTE_ADDR="192.0.2.34",
            )

            self.assertEqual(response.status_code, 200)
            self.assertNotIn("_auth_user_id", self.client.session)

            self.member.user.refresh_from_db()
            self.assertFalse(self.member.user.is_active)
            self.assertFalse(
                self.member.user.has_usable_password()
            )

            self.assertTrue(
                PersonnelTemporaryCredential.objects.filter(
                    membership=self.member,
                ).exists()
            )
