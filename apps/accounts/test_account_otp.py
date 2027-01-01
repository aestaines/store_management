from django.contrib.auth.models import AnonymousUser, Group
from django.core.exceptions import PermissionDenied
from django.test import TestCase

from .account_otp import resolve_account_otp
from .authentication_policy import OTPPolicy
from .business_access import create_business_entity
from .models import User, BusinessEntityMembership


class AccountOTPTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="otp-user", email="otp-user@example.test")
        self.owner = User.objects.create_user(username="otp-owner", email="otp-owner@example.test")
        self.business = create_business_entity(owner=self.owner, code="OTP-BIZ", registered_name="OTP Business")

    def test_ordinary_preference(self):
        self.assertEqual(resolve_account_otp(self.user), (OTPPolicy.OPTIONAL, False))
        User.objects.filter(pk=self.user.pk).update(otp_enabled=True)
        self.assertEqual(resolve_account_otp(self.user), (OTPPolicy.OPTIONAL, True))

    def test_owner_requires_otp(self):
        self.assertEqual(resolve_account_otp(self.owner), (OTPPolicy.REQUIRED, True))

    def test_admin_grant_and_revocation(self):
        membership = BusinessEntityMembership.objects.create(
            user=self.user, business_entity=self.business, role="administrator",
        )
        self.assertEqual(resolve_account_otp(self.user), (OTPPolicy.REQUIRED, True))
        membership.is_active = False
        membership.save(update_fields=["is_active"])
        self.assertEqual(resolve_account_otp(self.user), (OTPPolicy.OPTIONAL, False))

    def test_platform_and_staff_privileges(self):
        for flags in ({"is_superuser": True}, {"is_superuser": False, "is_staff": True}):
            User.objects.filter(pk=self.user.pk).update(**flags)
            self.assertEqual(resolve_account_otp(self.user), (OTPPolicy.REQUIRED, True))

    def test_legacy_group_requires_otp(self):
        self.user.groups.add(Group.objects.create(name="Store Owner"))
        self.assertEqual(resolve_account_otp(self.user), (OTPPolicy.REQUIRED, True))

    def test_inactive_and_anonymous_denied(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        for actor in (self.user, AnonymousUser()):
            with self.assertRaises(PermissionDenied):
                resolve_account_otp(actor)
