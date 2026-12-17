from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity, add_business_administrator


class AdministratorPermissionViewTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="uiowner", email="uiowner@example.com")
        self.delegate = User.objects.create_user(username="uidelegate", email="uidelegate@example.com")
        self.other = User.objects.create_user(username="uiother", email="uiother@example.com")
        self.a = create_business_entity(owner=self.owner, code="UIA", registered_name="UI A")
        self.b = create_business_entity(owner=self.other, code="UIB", registered_name="UI B")
        self.ma = add_business_administrator(actor=self.owner, business_entity=self.a, user=self.delegate)
        self.mb = add_business_administrator(actor=self.other, business_entity=self.b, user=self.delegate)
        self.url = reverse("stores:business_administrator_permissions", args=[self.a.pk, self.ma.pk])

    def test_owner_can_view_and_replace_permissions(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertFalse(self.ma.permission_grants.exists())
        self.assertEqual(self.client.post(self.url, {"permissions": ["reports.view"]}).status_code, 302)
        self.assertEqual(list(self.ma.permission_grants.values_list("code", flat=True)), ["reports.view"])
        self.assertEqual(self.client.post(self.url, {}).status_code, 302)
        self.assertFalse(self.ma.permission_grants.exists())

    def test_forged_and_cross_tenant_requests(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(self.url, {"permissions": ["ownership.transfer"]}).status_code, 200)
        foreign = reverse("stores:business_administrator_permissions", args=[self.a.pk, self.mb.pk])
        self.assertEqual(self.client.post(foreign, {"permissions": ["reports.view"]}).status_code, 404)
        self.client.force_login(self.delegate)
        self.assertEqual(self.client.post(self.url, {"permissions": ["reports.view"]}).status_code, 403)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertFalse(self.ma.permission_grants.exists())
        self.assertFalse(self.mb.permission_grants.exists())

    def test_csrf_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertEqual(client.post(self.url, {"permissions": ["reports.view"]}).status_code, 403)
        self.assertFalse(self.ma.permission_grants.exists())
