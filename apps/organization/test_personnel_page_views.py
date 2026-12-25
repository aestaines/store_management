from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from apps.accounts.business_access import create_business_entity, add_business_administrator
from apps.accounts.models import User, BusinessEntityStaffMembership
from apps.core.entitlements import ModuleStatus
from apps.core.models import RegisteredModule, RegisteredPage


@patch("apps.organization.page_assignments.subscription_snapshot")
@patch("apps.organization.page_assignments.module_status", return_value=ModuleStatus(True, "ready"))
class PersonnelPageEditorViewTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", email="owner@example.test")
        self.other = User.objects.create_user(username="other", email="other@example.test")
        self.worker = User.objects.create_user(username="worker", email="worker@example.test")
        self.admin = User.objects.create_user(username="delegate", email="delegate@example.test")
        self.business = create_business_entity(owner=self.owner, code="ONE", registered_name="One")
        self.foreign = create_business_entity(owner=self.other, code="TWO", registered_name="Two")
        add_business_administrator(actor=self.owner, business_entity=self.business, user=self.admin)
        self.member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.business, user=self.worker, created_by=self.owner,
            employee_id="EMP001", lifecycle_status="active", is_active=True, restricted_login=True,
        )
        foreign_worker = User.objects.create_user(
            username="foreign-worker", email="foreign-worker@example.test",
        )
        self.foreign_member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.foreign, user=foreign_worker, created_by=self.other,
            employee_id="EMP002", lifecycle_status="active", is_active=True,
        )
        from apps.stores.models import Store
        from apps.accounts.store_access import assign_user_to_store
        branch = Store.objects.create(
            business_entity=self.business,
            code="ONE-TEST", name="Test Branch",
        )
        assign_user_to_store(self.worker, branch, make_primary=True)
        module = RegisteredModule.objects.create(key="aes.platform.dashboard", plugin="aes.platform", definition={})
        self.page = RegisteredPage.objects.create(key="dashboard.home", module=module, label="Dashboard", is_active=True)
        self.url = reverse("organization:personnel_pages", args=[self.business.pk, self.member.pk])

    def test_owner_allow_deny_inherit_and_stale_submission(self, status, snapshot):
        self.client.force_login(self.owner)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Dashboard")
        token = response.context["form"].initial["snapshot"]
        field = "page_dashboard.home"
        self.assertEqual(self.client.post(self.url, {"snapshot": token, field: "allow"}).status_code, 302)
        self.assertEqual(self.member.page_overrides.get().decision, "allow")
        response = self.client.post(self.url, {"snapshot": token, field: "deny"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertEqual(self.member.page_overrides.get().decision, "allow")
        token = self.client.get(self.url).context["form"].initial["snapshot"]
        self.assertEqual(self.client.post(self.url, {"snapshot": token, field: "deny"}).status_code, 302)
        self.assertEqual(self.member.page_overrides.get().decision, "deny")
        token = self.client.get(self.url).context["form"].initial["snapshot"]
        self.assertEqual(self.client.post(self.url, {"snapshot": token, field: "inherit"}).status_code, 302)
        self.assertFalse(self.member.page_overrides.exists())

    def test_nonowner_and_foreign_membership_denied(self, status, snapshot):
        for actor in (self.other, self.worker, self.admin):
            self.client.force_login(actor)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.client.post(self.url, {}).status_code, 403)
        self.client.force_login(self.owner)
        url = reverse("organization:personnel_pages", args=[self.business.pk, self.foreign_member.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.assertFalse(self.member.page_overrides.exists())
        self.assertFalse(self.foreign_member.page_overrides.exists())
