from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import (
    AdministratorInvitation, BusinessEntityMembership, User, UserStoreAssignment,
)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AdministratorInvitationTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", email="owner@example.test")
        self.entity = create_business_entity(owner=self.owner, code="ONE", registered_name="Example Company")
        self.client.force_login(self.owner)
        self.send = reverse("accounts:invite_administrator", args=[self.entity.pk])
        self.accept = reverse("accounts:accept_administrator")
        self.visitor = Client()
        self.email = "delegate@example.test"

    def issue(self):
        self.assertEqual(self.client.post(self.send, {"email": self.email}).status_code, 302)
        code = mail.outbox[-1].body.splitlines()[2]
        self.assertNotEqual(code, AdministratorInvitation.objects.get().code_hash)
        self.assertFalse(User.objects.filter(email=self.email).exists())
        return {"code": code, "action": "register", "username": "delegate",
                "password1": "Synthetic-only-0092!", "password2": "Synthetic-only-0092!"}

    def test_verified_registration_login_and_replay(self):
        data = self.issue()
        self.assertContains(self.visitor.post(self.accept, {"code": data["code"]}), "Example Company")
        self.assertRedirects(self.visitor.post(self.accept, data), reverse("accounts:login"))
        user = User.objects.get(email=self.email)
        self.assertFalse(user.is_superuser or user.is_staff or user.store_id or user.groups.exists())
        self.assertFalse(UserStoreAssignment.objects.filter(user=user).exists())
        self.assertFalse(user.has_perm("accounts.use_pos"))
        membership = user.business_memberships.get()
        self.assertEqual(membership.business_entity, self.entity)
        self.assertEqual(membership.role, BusinessEntityMembership.Role.ADMINISTRATOR)
        self.assertFalse(membership.permission_grants.exists())
        self.assertEqual(self.visitor.post(self.accept, data).status_code, 400)
        response = self.visitor.post(reverse("accounts:login"),
                                     {"username": user.username, "password": data["password1"]})
        self.assertRedirects(response, reverse("accounts:business_user_list"))
        self.assertEqual(self.visitor.post(self.send, {"email": "other@example.test"}).status_code, 403)

    def test_delegate_titles_and_pending_permissions(self):
        self.assertEqual(self.visitor.post(self.accept, self.issue()).status_code, 302)
        delegate = User.objects.get(email=self.email)
        self.visitor.force_login(delegate)
        profile = reverse("accounts:profile")
        response = self.visitor.get(profile)
        self.assertContains(response, "Business Administrator")
        self.assertContains(response, "Example Company")
        self.assertContains(response, "Permissions pending")
        self.assertNotContains(response, "No role")
        self.assertNotContains(self.visitor.get(reverse("accounts:business_user_list")), "No role")
        membership = delegate.business_memberships.get()
        membership.permission_grants.create(code="reports.view")
        self.assertNotContains(self.visitor.get(profile), "Permissions pending")
        membership.is_active = False
        membership.save(update_fields=["is_active"])
        self.assertNotContains(self.visitor.get(profile), "Business Administrator")
        self.assertFalse(delegate.groups.exists())

    def test_cancellation_and_foreign_scope(self):
        data = self.issue()
        invitation = AdministratorInvitation.objects.get()
        cancel = reverse("accounts:cancel_administrator_invitation", args=[self.entity.pk, invitation.pk])
        outsider = User.objects.create_user(username="elsewhere", email="elsewhere@example.test")
        other = create_business_entity(owner=outsider, code="TWO", registered_name="Other")
        self.client.force_login(outsider)
        self.assertEqual(self.client.post(self.send, {"email": self.email}).status_code, 403)
        self.assertEqual(self.client.post(cancel).status_code, 403)
        wrong = reverse("accounts:cancel_administrator_invitation", args=[other.pk, invitation.pk])
        self.assertEqual(self.client.post(wrong).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(cancel).status_code, 405)
        self.assertEqual(self.client.post(cancel).status_code, 302)
        self.assertEqual(self.visitor.post(self.accept, data).status_code, 400)

    def test_expired_and_invalid_codes(self):
        data = self.issue()
        self.assertEqual(self.visitor.post(self.accept, {**data, "code": "invalid"}).status_code, 400)
        AdministratorInvitation.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.visitor.post(self.accept, data).status_code, 400)
        self.assertFalse(User.objects.filter(email=self.email).exists())

    def test_authority_checked_again(self):
        data = self.issue()
        self.owner.business_memberships.update(is_active=False)
        self.assertEqual(self.visitor.post(self.accept, data).status_code, 403)
        self.assertFalse(User.objects.filter(email=self.email).exists())

    def test_existing_login_is_never_overwritten(self):
        data = self.issue()
        existing = User.objects.create_user(username="existing", email=self.email)
        self.assertEqual(self.visitor.post(self.accept, data).status_code, 400)
        self.assertFalse(existing.business_memberships.exists())

    def test_delivery_failure_and_invalid_password(self):
        with patch("apps.accounts.administrator_invitations.send_mail", return_value=0):
            self.assertContains(self.client.post(self.send, {"email": self.email}), "Email delivery failed")
        self.assertFalse(AdministratorInvitation.objects.exists())
        data = self.issue()
        self.assertEqual(self.visitor.post(self.accept, {**data, "password2": "wrong"}).status_code, 200)
        self.assertTrue(AdministratorInvitation.objects.exists())
        self.assertFalse(User.objects.filter(email=self.email).exists())

@override_settings(
    APP_ENV="test",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    OTP_LOGIN_INTEGRATION_ENABLED=True,
    OTP_TEST_BYPASS=False,
)
class AdministratorInvitationOTPIntegrationTests(TransactionTestCase):
    """Verify privileged account onboarding with actual OTP enforcement."""

    def setUp(self):
        self.password = "Owner-example!482"

        self.owner = User.objects.create_user(
            username="otp-owner",
            email="otp-owner@example.test",
            password=self.password,
        )

        self.entity = create_business_entity(
            owner=self.owner,
            code="OTP-ONE",
            registered_name="OTP Example Company",
        )

        self.send = reverse(
            "accounts:invite_administrator",
            args=[self.entity.pk],
        )

        self.accept = reverse("accounts:accept_administrator")
        self.login_url = reverse("accounts:login")
        self.verify_url = reverse("accounts:otp_verify")
        self.email = "otp-delegate@example.test"
        self.visitor = Client()

    def complete_otp(self, client, user, password, ip):
        import re

        previous_mail_count = len(mail.outbox)

        response = client.post(
            self.login_url,
            {
                "username": user.username,
                "password": password,
            },
            REMOTE_ADDR=ip,
        )

        self.assertRedirects(
            response,
            self.verify_url,
            fetch_redirect_response=False,
        )

        self.assertNotIn("_auth_user_id", client.session)
        self.assertEqual(
            len(mail.outbox),
            previous_mail_count + 1,
        )
        self.assertEqual(mail.outbox[-1].to, [user.email])

        code = re.search(
            r"\b[0-9]{6}\b",
            mail.outbox[-1].body,
        ).group()

        response = client.post(
            self.verify_url,
            {"action": "verify", "code": code},
            REMOTE_ADDR=ip,
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            client.session.get("_auth_user_id"),
            str(user.pk),
        )

        self.assertEqual(
            client.get(reverse("accounts:profile")).status_code,
            200,
        )

    def issue(self):
        self.complete_otp(
            self.client,
            self.owner,
            self.password,
            "192.0.2.41",
        )

        response = self.client.post(
            self.send,
            {"email": self.email},
            REMOTE_ADDR="192.0.2.41",
        )

        self.assertEqual(response.status_code, 302)

        code = mail.outbox[-1].body.splitlines()[2]

        self.assertFalse(
            User.objects.filter(email=self.email).exists()
        )

        return {
            "code": code,
            "action": "register",
            "username": "otp-delegate",
            "password1": "Quartz!River#7294",
            "password2": "Quartz!River#7294",
        }

    def test_administrator_activation_requires_mandatory_otp(self):
        data = self.issue()

        response = self.visitor.post(
            self.accept,
            data,
            REMOTE_ADDR="192.0.2.42",
        )

        if response.status_code == 200:
            form = (
                response.context.get("form")
                if response.context is not None
                else None
            )
            errors = (
                form.errors.as_json()
                if form is not None
                else "Registration form unavailable"
            )
            self.fail(
                f"Administrator registration rejected: {errors}"
            )

        self.assertRedirects(
            response,
            self.login_url,
            fetch_redirect_response=False,
        )

        self.assertNotIn(
            "_auth_user_id",
            self.visitor.session,
        )

        user = User.objects.get(email=self.email)

        self.assertTrue(user.is_active)
        self.assertFalse(user.otp_enabled)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

        membership = user.business_memberships.get()

        self.assertEqual(
            membership.business_entity_id,
            self.entity.pk,
        )

        self.assertEqual(
            membership.role,
            BusinessEntityMembership.Role.ADMINISTRATOR,
        )

        self.assertTrue(membership.is_active)
        self.assertFalse(membership.permission_grants.exists())

        self.assertFalse(
            UserStoreAssignment.objects.filter(user=user).exists()
        )

        self.assertFalse(
            AdministratorInvitation.objects.filter(
                code_hash__isnull=False,
            ).exists()
        )

        self.complete_otp(
            self.visitor,
            user,
            data["password1"],
            "192.0.2.42",
        )

        self.assertEqual(
            self.visitor.get(
                reverse("accounts:business_user_list")
            ).status_code,
            200,
        )

        self.assertEqual(
            self.visitor.post(
                self.send,
                {"email": "unauthorized@example.test"},
            ).status_code,
            403,
        )

    def test_consumed_administrator_invitation_cannot_authenticate(self):
        data = self.issue()

        response = self.visitor.post(
            self.accept,
            data,
            REMOTE_ADDR="192.0.2.43",
        )

        if response.status_code == 200:
            form = (
                response.context.get("form")
                if response.context is not None
                else None
            )
            errors = (
                form.errors.as_json()
                if form is not None
                else "Registration form unavailable"
            )
            self.fail(
                f"Administrator registration rejected: {errors}"
            )

        self.assertRedirects(
            response,
            self.login_url,
            fetch_redirect_response=False,
        )

        self.assertNotIn(
            "_auth_user_id",
            self.visitor.session,
        )

        replay_client = Client()

        response = replay_client.post(
            self.accept,
            data,
            REMOTE_ADDR="192.0.2.44",
        )

        self.assertEqual(response.status_code, 400)

        self.assertNotIn(
            "_auth_user_id",
            replay_client.session,
        )

        self.assertEqual(
            User.objects.filter(email=self.email).count(),
            1,
        )

    def test_business_owner_requires_otp_when_preference_is_off(self):
        self.owner.refresh_from_db()

        self.assertFalse(self.owner.otp_enabled)
        self.assertFalse(self.owner.is_staff)
        self.assertFalse(self.owner.is_superuser)

        self.complete_otp(
            self.client,
            self.owner,
            self.password,
            "192.0.2.45",
        )
