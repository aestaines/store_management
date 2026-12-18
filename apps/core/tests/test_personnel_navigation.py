from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity
from apps.core.navigation import build_navigation


class PersonnelNavigationTests(TestCase):
    def test_navigation_requires_business_administration(self):
        U = get_user_model()
        owner = U.objects.create_user(username="owner", email="owner@example.com")
        outsider = U.objects.create_user(username="other", email="other@example.com")
        admin = U.objects.create_superuser(username="admin", email="admin@example.com", password="test-password")
        create_business_entity(owner=owner, code="A", registered_name="A")
        def links(user):
            return [i for i in build_navigation(user, "accounts:personnel_branches")
                    if i.get("label") == "Business Users"]
        self.assertEqual(len(links(owner)), 1)
        self.assertTrue(links(owner)[0]["active"])
        self.assertEqual(links(owner)[0]["href"], reverse("accounts:business_user_list"))
        self.assertNotIn(reverse("accounts:personnel_list"),
                         [i.get("href") for i in build_navigation(owner, "accounts:personnel_list")])
        self.assertTrue(links(admin))
        self.assertFalse(links(outsider))
        owner.is_active = False
        self.assertFalse(links(owner))
