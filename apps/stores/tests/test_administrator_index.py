from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model
from apps.accounts.business_access import create_business_entity, add_business_administrator
from apps.core.navigation import build_navigation


class AdministratorIndexTests(TestCase):
    def test_index_and_navigation_follow_business_membership(self):
        User = get_user_model()
        owner = User.objects.create_user(username="indexowner", email="indexowner@example.com")
        delegate = User.objects.create_user(username="indexdelegate", email="indexdelegate@example.com")
        outsider = User.objects.create_user(username="indexoutsider", email="indexoutsider@example.com")
        entity = create_business_entity(owner=owner, code="IDX1", registered_name="Authorized Business")
        create_business_entity(owner=outsider, code="IDX2", registered_name="Foreign Business")
        add_business_administrator(actor=owner, business_entity=entity, user=delegate)
        url = reverse("stores:business_administrator_index")
        directory = reverse("accounts:business_user_list")
        for actor in (owner, delegate):
            self.client.force_login(actor)
            response = self.client.get(url)
            self.assertContains(response, "Authorized Business")
            self.assertNotContains(response, "Foreign Business")
            nav = build_navigation(actor, "stores:business_administrator_index")
            self.assertTrue(any(i.get("href") == directory and i["active"] for i in nav))
            self.assertFalse(any(i.get("href") == url for i in nav))
            self.assertContains(self.client.get(directory), f'href="{url}"')
            selected = self.client.get(directory, {"business": entity.pk})
            detail = reverse("stores:business_administrators", args=[entity.pk])
            self.assertContains(selected, f'href="{detail}"')
            self.assertContains(self.client.get(detail), f'href="{directory}?business={entity.pk}"')
        delegate.business_memberships.update(is_active=False)
        self.client.force_login(delegate)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertFalse(any(item.get("href") == directory for item in build_navigation(delegate, "")))
