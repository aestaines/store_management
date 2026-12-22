from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User
from apps.core.entitlements import ModuleStatus
from apps.core.models import RegisteredModule, RegisteredPage
from .models import JobPosition


@patch("apps.organization.page_assignments.subscription_snapshot")
@patch("apps.organization.page_assignments.module_status", return_value=ModuleStatus(True, "ready"))
class PageEditorViewTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", email="owner@example.test")
        self.other = User.objects.create_user(username="other", email="other@example.test")
        self.business = create_business_entity(owner=self.owner, code="ONE", registered_name="One")
        self.foreign = create_business_entity(owner=self.other, code="TWO", registered_name="Two")
        self.position = JobPosition.objects.create(business_entity=self.business, code="cashier", title="Cashier")
        self.foreign_position = JobPosition.objects.create(business_entity=self.foreign, code="cashier", title="Cashier")
        module = RegisteredModule.objects.create(key="aes.platform.dashboard", plugin="aes.platform", definition={})
        self.page = RegisteredPage.objects.create(key="dashboard.home", module=module, label="Dashboard", is_active=True)
        self.url = reverse("organization:position_pages", args=[self.business.pk, self.position.pk])

    def test_owner_grant_revoke_and_stale_submission(self, status, snapshot):
        self.client.force_login(self.owner)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Dashboard")
        token = response.context["form"].initial["snapshot"]
        self.assertEqual(self.client.post(self.url, {"snapshot": token, "pages": [self.page.pk]}).status_code, 302)
        self.assertTrue(self.position.page_grants.get().is_allowed)
        response = self.client.post(self.url, {"snapshot": token})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertTrue(self.position.page_grants.get().is_allowed)
        token = self.client.get(self.url).context["form"].initial["snapshot"]
        self.assertEqual(self.client.post(self.url, {"snapshot": token}).status_code, 302)
        self.assertFalse(self.position.page_grants.get().is_allowed)

    def test_foreign_owner_and_position_denied(self, status, snapshot):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {}).status_code, 403)
        self.client.force_login(self.owner)
        url = reverse("organization:position_pages", args=[self.business.pk, self.foreign_position.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertFalse(self.position.page_grants.exists())
