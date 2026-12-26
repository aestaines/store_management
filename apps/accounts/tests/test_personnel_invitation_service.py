from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.staff_branch_access import assign_staff_branch
from apps.accounts.models import PersonnelInvitation
from apps.accounts.personnel_invitations import issue_personnel_invitation, cancel_personnel_invitation
from apps.stores.models import Store


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PersonnelInvitationServiceTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user(username="owner", email="owner@example.test")
        self.outsider = U.objects.create_user(username="outsider", email="other@example.test")
        self.entity = create_business_entity(owner=self.owner, code="A", registered_name="A")
        self.branch = Store.objects.create(name="Main", code="A1", business_entity=self.entity)
        self.member = provision_staff_account(actor=self.owner, business_entity=self.entity,
            username="staff", email="staff@example.test", role="Cashier", employee_id="E1")

    def ready(self):
        assign_staff_branch(actor=self.owner, business_entity=self.entity, user=self.member.user, store=self.branch)

    def issue(self, **kwargs):
        return issue_personnel_invitation(actor=self.owner, membership=self.member, **kwargs)

    def test_requires_readiness_and_authority(self):
        with self.assertRaises(ValidationError):
            self.issue()
        self.ready()
        with self.assertRaises(PermissionDenied):
            issue_personnel_invitation(actor=self.outsider, membership=self.member)
        self.assertFalse(PersonnelInvitation.objects.exists())

    def test_issue_resend_cancel_without_activation(self):
        self.ready()
        first = self.issue()
        self.assertEqual(mail.outbox[0].to, ["staff@example.test"])
        self.assertNotIn(first.code_hash, mail.outbox[0].body)
        with self.assertRaises(ValidationError):
            self.issue(resend=True)
        PersonnelInvitation.objects.filter(pk=first.pk).update(created_at=timezone.now()-timedelta(minutes=2))
        type(self.member).objects.filter(pk=self.member.pk).update(invitation_last_sent_at=timezone.now()-timedelta(minutes=2))
        second = self.issue(resend=True)
        self.assertNotEqual(first.code_hash, second.code_hash)
        self.assertEqual(PersonnelInvitation.objects.count(), 1)
        self.assertTrue(cancel_personnel_invitation(actor=self.owner, membership=self.member))
        self.assertFalse(PersonnelInvitation.objects.exists())
        self.member.user.refresh_from_db()
        self.assertFalse(self.member.user.is_active)

    def test_failed_delivery_rolls_back(self):
        self.ready()
        with patch("apps.accounts.personnel_invitations.send_mail", side_effect=OSError):
            with self.assertRaises(OSError):
                self.issue()
        self.assertFalse(PersonnelInvitation.objects.exists())


    def test_validation_expiry_and_revocation(self):
        from apps.accounts.personnel_invitations import validate_personnel_invitation
        self.ready()
        with patch("apps.accounts.personnel_invitations.secrets.token_urlsafe", return_value="private-test-code"):
            invitation = self.issue()
        self.assertEqual(validate_personnel_invitation(code="private-test-code").pk, invitation.pk)
        with self.assertRaises(ValidationError):
            validate_personnel_invitation(code="wrong")
        PersonnelInvitation.objects.filter(pk=invitation.pk).update(expires_at=timezone.now())
        with self.assertRaises(ValidationError):
            validate_personnel_invitation(code="private-test-code")
        PersonnelInvitation.objects.filter(pk=invitation.pk).update(expires_at=timezone.now()+timedelta(hours=1))
        self.owner.is_active = False
        self.owner.save(update_fields=["is_active"])
        with self.assertRaises(ValidationError):
            validate_personnel_invitation(code="private-test-code")
        self.member.user.refresh_from_db()
        self.assertFalse(self.member.user.is_active)


    def test_password_setup_validation_preserves_pending_account(self):
        from apps.accounts.personnel_invitations import validate_personnel_password_setup
        self.ready()
        with patch("apps.accounts.personnel_invitations.secrets.token_urlsafe", return_value="setup-code"):
            invitation = self.issue()
        with self.assertRaises(ValidationError):
            validate_personnel_password_setup(code="setup-code", password="123", confirmation="123")
        with self.assertRaises(ValidationError):
            validate_personnel_password_setup(code="setup-code", password="Strong-example!42", confirmation="different")
        validate_personnel_password_setup(code="setup-code", password="Strong-example!42", confirmation="Strong-example!42")
        self.member.user.refresh_from_db()
        self.member.refresh_from_db()
        self.assertFalse(self.member.user.is_active)
        self.assertFalse(self.member.user.has_usable_password())
        self.assertEqual(self.member.lifecycle_status, "pending")
        self.assertTrue(PersonnelInvitation.objects.filter(pk=invitation.pk).exists())
        cancel_personnel_invitation(actor=self.owner, membership=self.member)
        with self.assertRaises(ValidationError):
            validate_personnel_password_setup(code="setup-code", password="Strong-example!42", confirmation="Strong-example!42")


    def test_acceptance_activates_restricted_login_and_consumes_code(self):
        from apps.accounts.personnel_invitations import accept_personnel_invitation
        from django.urls import reverse
        self.ready()
        with patch("apps.accounts.personnel_invitations.secrets.token_urlsafe", return_value="accept-code"):
            self.issue()
        password = "Strong-example!42"
        user = accept_personnel_invitation(code="accept-code", password=password, confirmation=password)
        self.member.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertTrue(user.check_password(password))
        self.assertTrue(self.member.restricted_login)
        self.assertTrue(self.member.is_active)
        self.assertEqual(self.member.lifecycle_status, "active")
        self.assertFalse(user.groups.exists())
        self.assertFalse(PersonnelInvitation.objects.exists())
        with self.assertRaises(ValidationError):
            accept_personnel_invitation(code="accept-code", password=password, confirmation=password)
        self.assertTrue(self.client.login(username=user.username, password=password))
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 200)
        self.assertEqual(self.client.get(reverse("sales:pos")).status_code, 403)

    def test_activation_rolls_back_on_audit_failure(self):
        from apps.accounts.personnel_invitations import accept_personnel_invitation
        self.ready()
        with patch("apps.accounts.personnel_invitations.secrets.token_urlsafe", return_value="rollback-code"):
            invitation = self.issue()
        with patch("apps.accounts.personnel_invitations._log", side_effect=RuntimeError("audit failed")):
            with self.assertRaises(RuntimeError):
                accept_personnel_invitation(code="rollback-code", password="Strong-example!42", confirmation="Strong-example!42")
        self.member.refresh_from_db()
        self.member.user.refresh_from_db()
        self.assertFalse(self.member.user.is_active)
        self.assertFalse(self.member.user.has_usable_password())
        self.assertFalse(self.member.restricted_login)
        self.assertEqual(self.member.lifecycle_status, "pending")
        self.assertTrue(PersonnelInvitation.objects.filter(pk=invitation.pk).exists())


    def test_acceptance_page_and_csrf(self):
        from django.test import Client
        from django.urls import reverse
        self.ready()
        with patch("apps.accounts.personnel_invitations.secrets.token_urlsafe", return_value="page-code"):
            self.issue()
        url = reverse("accounts:accept_personnel")
        data = {"code": "page-code", "password": "Strong-example!42", "confirmation": "Strong-example!42"}
        client = Client(enforce_csrf_checks=True)
        response = client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(client.post(url, data).status_code, 403)
        data["csrfmiddlewaretoken"] = client.cookies["csrftoken"].value
        self.assertRedirects(client.post(url, data), reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", client.session)
        self.assertEqual(client.post(url, data).status_code, 400)


    def test_management_view_scope_and_status_filters(self):
        from django.urls import reverse
        from apps.accounts.personnel import personnel_for_user
        self.ready()
        url = reverse("accounts:personnel_invitation", args=[self.member.pk])
        self.client.force_login(self.outsider)
        self.assertIn(self.client.post(url, {"action": "send"}).status_code, (403, 404))
        self.assertFalse(PersonnelInvitation.objects.exists())
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertTrue(personnel_for_user(self.owner, status="pending").filter(pk=self.member.pk).exists())
        self.assertRedirects(self.client.post(url, {"action": "send"}), url)
        invitation = PersonnelInvitation.objects.get(membership=self.member)
        self.assertIn(reverse("accounts:accept_personnel"), mail.outbox[-1].body)
        self.assertTrue(personnel_for_user(self.owner, status="invited").filter(pk=self.member.pk).exists())
        self.assertFalse(personnel_for_user(self.owner, status="pending").filter(pk=self.member.pk).exists())
        PersonnelInvitation.objects.filter(pk=invitation.pk).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertTrue(personnel_for_user(self.owner, status="expired").filter(pk=self.member.pk).exists())
        self.assertRedirects(self.client.post(url, {"action": "cancel"}), url)
        self.assertFalse(PersonnelInvitation.objects.exists())


    def test_cancel_does_not_reset_send_cooldown(self):
        self.ready()
        self.issue()
        cancel_personnel_invitation(actor=self.owner, membership=self.member)
        with self.assertRaises(ValidationError):
            self.issue()
        self.assertFalse(PersonnelInvitation.objects.exists())
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(
        APP_ENV="test",
        OTP_LOGIN_INTEGRATION_ENABLED=True,
        OTP_TEST_BYPASS=False,
    )
    def test_email_activation_then_centralized_password_login(self):
        from django.urls import reverse

        self.ready()

        with patch(
            "apps.accounts.personnel_invitations.secrets.token_urlsafe",
            return_value="otp-activation-test-code",
        ):
            self.issue()

        password = "Strong-example!42"

        response = self.client.post(
            reverse("accounts:accept_personnel"),
            {
                "code": "otp-activation-test-code",
                "password": password,
                "confirmation": password,
            },
            REMOTE_ADDR="192.0.2.31",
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
            REMOTE_ADDR="192.0.2.31",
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

@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class PersonnelInvitationOTPIntegrationTests(TransactionTestCase):
    """Exercise real OTP orchestration with independent transactions."""

    setUp = PersonnelInvitationServiceTests.setUp
    ready = PersonnelInvitationServiceTests.ready
    issue = PersonnelInvitationServiceTests.issue

    @override_settings(
        APP_ENV="test",
        OTP_LOGIN_INTEGRATION_ENABLED=True,
        OTP_TEST_BYPASS=False,
    )
    def test_email_activated_user_with_otp_enabled_requires_verification(self):
        import re
        from django.urls import reverse

        self.ready()

        with patch(
            "apps.accounts.personnel_invitations.secrets.token_urlsafe",
            return_value="otp-opted-in-activation-code",
        ):
            self.issue()

        password = "Strong-example!42"

        response = self.client.post(
            reverse("accounts:accept_personnel"),
            {
                "code": "otp-opted-in-activation-code",
                "password": password,
                "confirmation": password,
            },
            REMOTE_ADDR="192.0.2.32",
        )

        self.assertRedirects(
            response,
            reverse("accounts:login"),
            fetch_redirect_response=False,
        )

        self.assertNotIn("_auth_user_id", self.client.session)

        user = self.member.user
        user.refresh_from_db()
        user.otp_enabled = True
        user.save(update_fields=["otp_enabled"])

        previous_mail_count = len(mail.outbox)

        response = self.client.post(
            reverse("accounts:login"),
            {
                "username": user.username,
                "password": password,
            },
            REMOTE_ADDR="192.0.2.32",
        )

        self.assertRedirects(
            response,
            reverse("accounts:otp_verify"),
            fetch_redirect_response=False,
        )

        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(len(mail.outbox), previous_mail_count + 1)

        code = re.search(
            r"\b[0-9]{6}\b",
            mail.outbox[-1].body,
        ).group()

        response = self.client.post(
            reverse("accounts:otp_verify"),
            {"action": "verify", "code": code},
            REMOTE_ADDR="192.0.2.32",
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.client.session.get("_auth_user_id"),
            str(user.pk),
        )

        self.assertEqual(
            self.client.get(reverse("accounts:profile")).status_code,
            200,
        )
