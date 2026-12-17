from django.urls import reverse
from django.test import TestCase
from django.contrib.auth import get_user_model
from apps.accounts.business_access import create_business_entity, add_business_administrator


class BusinessAdministratorsViewTests(TestCase):
    def test_membership_listing_is_tenant_scoped(self):
        User = get_user_model()
        owner = User.objects.create_user(username="listowner", email="listowner@example.com")
        delegate = User.objects.create_user(username="listdelegate", email="listdelegate@example.com")
        outsider = User.objects.create_user(username="listoutsider", email="listoutsider@example.com")
        entity = create_business_entity(owner=owner, code="LIST", registered_name="List business")
        foreign = create_business_entity(owner=outsider, code="OTHER", registered_name="Other business")
        add_business_administrator(actor=owner, business_entity=entity, user=delegate)
        url = reverse("stores:business_administrators", args=[entity.pk])
        self.client.force_login(delegate)
        response = self.client.get(url)
        self.assertContains(response, "@listowner")
        self.assertContains(response, "@listdelegate")
        self.assertNotContains(response, "@listoutsider")
        self.assertFalse(response.context["can_manage"])
        self.assertEqual(self.client.get(reverse("stores:business_administrators", args=[foreign.pk])).status_code, 404)
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(owner)
        self.assertTrue(self.client.get(url).context["can_manage"])
