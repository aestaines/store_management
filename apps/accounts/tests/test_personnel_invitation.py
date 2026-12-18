import hashlib

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from datetime import timedelta

from apps.accounts.models import BusinessEntityStaffMembership, PersonnelInvitation
from apps.stores.models import BusinessEntity


class PersonnelInvitationStorageTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.actor = User.objects.create_user(username="inviter", email="inviter@example.com")
        self.user = User.objects.create_user(username="pending", email="pending@example.com", is_active=False)
        self.business = BusinessEntity.objects.create(code="INV", registered_name="Invitation Business")
        self.membership = BusinessEntityStaffMembership.objects.create(
            business_entity=self.business, user=self.user, created_by=self.actor,
            employee_id="EMP-1", role="Cashier", lifecycle_status="pending", is_active=False,
        )

    def create_invitation(self, code):
        return PersonnelInvitation.objects.create(
            membership=self.membership, invited_by=self.actor, email=self.user.email,
            code_hash=hashlib.sha256(code.encode()).hexdigest(),
            expires_at=timezone.now() + timedelta(hours=24),
        )

    def test_storage_does_not_activate_account(self):
        invitation = self.create_invitation("test-token")
        self.assertNotEqual(invitation.code_hash, "test-token")
        self.user.refresh_from_db()
        self.membership.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertFalse(self.user.has_usable_password())
        self.assertFalse(self.membership.is_active)
        self.assertEqual(self.membership.lifecycle_status, "pending")

    def test_only_one_outstanding_invitation_per_membership(self):
        self.create_invitation("first")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create_invitation("second")
