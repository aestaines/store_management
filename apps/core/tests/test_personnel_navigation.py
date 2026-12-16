from django.contrib.auth import get_user_model
from django.test import TestCase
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
                    if i.get("label") == "Personnel Management"]
        self.assertTrue(links(owner)[0]["active"])
        self.assertTrue(links(admin))
        self.assertFalse(links(outsider))
        owner.is_active = False
        self.assertFalse(links(owner))
