from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.test import Client, TestCase, override_settings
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
