from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity
from apps.organization.services import create_position


class OrganizationViewsTests(TestCase):
    def test_business_scope_and_search(self):
        User = get_user_model()
        owner = User.objects.create_user(username="orgowner", email="orgowner@example.com")
        other = User.objects.create_user(username="orgother", email="orgother@example.com")
        a = create_business_entity(owner=owner, code="OA", registered_name="Organization A")
        b = create_business_entity(owner=other, code="OB", registered_name="Organization B")
        create_position(actor=owner, business_entity=a, code="local", title="Local engineer")
        create_position(actor=other, business_entity=b, code="foreign", title="Foreign engineer")
        self.client.force_login(owner)
        response = self.client.get(reverse("organization:overview", args=[a.pk]), {"tab": "positions", "q": "engineer"})
        self.assertContains(response, "Local engineer")
        self.assertNotContains(response, "Foreign engineer")
        self.assertEqual(self.client.get(reverse("organization:overview", args=[b.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("organization:overview", args=[a.pk])).status_code, 405)
