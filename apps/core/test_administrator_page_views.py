from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from apps.accounts.business_access import add_business_administrator, create_business_entity
from apps.accounts.models import User
from apps.core.entitlements import ModuleStatus
from .models import RegisteredModule, RegisteredPage


@patch("apps.organization.page_assignments.subscription_snapshot")
@patch("apps.organization.page_assignments.module_status", return_value=ModuleStatus(True, "ready"))
class AdministratorPageEditorTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", email="owner@example.test")
        self.admin = User.objects.create_user(username="delegate", email="delegate@example.test")
        self.other = User.objects.create_user(username="other", email="other@example.test")
        self.business = create_business_entity(owner=self.owner, code="ONE", registered_name="One")
        self.foreign = create_business_entity(owner=self.other, code="TWO", registered_name="Two")
        self.member = add_business_administrator(actor=self.owner, business_entity=self.business, user=self.admin)
        self.foreign_member = add_business_administrator(actor=self.other, business_entity=self.foreign, user=self.admin)
        module = RegisteredModule.objects.create(key="aes.platform.dashboard", plugin="aes.platform", definition={})
        self.page = RegisteredPage.objects.create(key="dashboard.home", module=module, label="Dashboard", is_active=True)
        self.url = reverse("stores:administrator_pages", args=[self.business.pk, self.member.pk])

    def test_owner_grant_revoke_and_stale_submission(self, status, snapshot):
        self.client.force_login(self.owner)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Dashboard")
        token = response.context["form"].initial["snapshot"]
        self.assertEqual(self.client.post(self.url, {"snapshot": token, "pages": [self.page.pk]}).status_code, 302)
        self.assertTrue(self.member.page_grants.filter(page=self.page).exists())
        response = self.client.post(self.url, {"snapshot": token})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertTrue(self.member.page_grants.exists())
        token = self.client.get(self.url).context["form"].initial["snapshot"]
        self.assertEqual(self.client.post(self.url, {"snapshot": token}).status_code, 302)
        self.assertFalse(self.member.page_grants.exists())

    def test_nonowner_and_foreign_membership_denied(self, status, snapshot):
        for actor in (self.admin, self.other):
            self.client.force_login(actor)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.client.post(self.url, {}).status_code, 403)
        self.client.force_login(self.owner)
        url = reverse("stores:administrator_pages", args=[self.business.pk, self.foreign_member.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertFalse(self.member.page_grants.exists())
        self.assertFalse(self.foreign_member.page_grants.exists())
