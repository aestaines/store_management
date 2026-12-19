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


    def test_metadata_mutations_are_scoped_and_post_only(self):
        from apps.organization.models import JobPosition
        User = get_user_model()
        owner = User.objects.create_user(username="mutowner", email="mutowner@example.com")
        other = User.objects.create_user(username="mutother", email="mutother@example.com")
        a = create_business_entity(owner=owner, code="MA", registered_name="Mutation A")
        b = create_business_entity(owner=other, code="MB", registered_name="Mutation B")
        self.client.force_login(owner)
        url = reverse("organization:metadata_create", args=[a.pk, "positions"])
        self.assertEqual(self.client.post(url, {"name": "Engineer", "code": "eng"}).status_code, 302)
        item = JobPosition.objects.get(business_entity=a, code="eng")
        self.assertEqual(self.client.post(reverse("organization:metadata_edit", args=[a.pk,"positions",item.pk]), {"name":"Senior Engineer","code":"eng"}).status_code,302)
        item.refresh_from_db()
        self.assertEqual(item.title,"Senior Engineer")
        status = reverse("organization:metadata_status", args=[a.pk,"positions",item.pk])
        self.assertEqual(self.client.get(status).status_code,405)
        self.assertEqual(self.client.post(status,{"status":"inactive"}).status_code,302)
        item.refresh_from_db()
        self.assertFalse(item.is_active)
        self.assertEqual(self.client.post(reverse("organization:metadata_create", args=[b.pk,"positions"]),{"name":"Forbidden","code":"bad"}).status_code,403)
