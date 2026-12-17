from django.contrib.auth import get_user_model
from django.test import TestCase
from apps.accounts.business_access import (
    create_business_entity, add_business_administrator, deactivate_business_membership,
    business_administration_role, can_manage_business_administrators,
)


class BusinessAuthorityTests(TestCase):
    def test_authority_is_business_specific_and_revocable(self):
        User = get_user_model()
        owner = User.objects.create_user(username="authorityowner", email="authorityowner@example.com")
        delegate = User.objects.create_user(username="authoritydelegate", email="authoritydelegate@example.com")
        platform = User.objects.create_superuser(username="authorityplatform", email="authorityplatform@example.com", password="test-password")
        a = create_business_entity(owner=owner, code="AUTHA", registered_name="Authority A")
        b = create_business_entity(owner=delegate, code="AUTHB", registered_name="Authority B")
        add_business_administrator(actor=owner, business_entity=a, user=delegate)
        self.assertEqual(business_administration_role(delegate, a), "administrator")
        self.assertEqual(business_administration_role(delegate, b), "owner")
        self.assertEqual(business_administration_role(platform, a), "platform")
        self.assertIsNone(business_administration_role(owner, b))
        self.assertFalse(can_manage_business_administrators(delegate, a))
        self.assertTrue(can_manage_business_administrators(delegate, b))
        self.assertTrue(can_manage_business_administrators(platform, a))
        deactivate_business_membership(actor=owner, business_entity=a, user=delegate)
        self.assertIsNone(business_administration_role(delegate, a))
        self.assertEqual(business_administration_role(delegate, b), "owner")
        delegate.is_active = False
        delegate.save(update_fields=["is_active"])
        self.assertIsNone(business_administration_role(delegate, b))
