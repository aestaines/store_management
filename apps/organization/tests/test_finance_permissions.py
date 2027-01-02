"""The unified permission editor must expose reviewed financial controls."""
import json

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse

from apps.accounts.models import BusinessEntityStaffMembership, UserStoreAssignment
from apps.core.action_registry import OBLIGATIONS, TREASURY
from apps.core.models import BusinessSubscription, PageRoute, ResourceCapability
from apps.core.page_action_registry import actions_for_page
from apps.core.test_sidebar import FULL_WORKSPACE, full_workspace
from apps.organization.models import JobPosition, PersonnelPositionAssignment
from apps.stores.business_workspace_session import KEY


PAGES = {
    "treasury.funds": "treasury:index",
    "treasury.expenses": "treasury:expense_list",
    "obligations.payables": "obligations:payables",
    "obligations.receivables": "obligations:receivables",
}


@override_settings(**{**FULL_WORKSPACE, "ERP_OBLIGATIONS_ENABLED": True,
                      "ERP_UNIFIED_PERMISSIONS_ENABLED": True})
@skipUnlessDBFeature("has_select_for_update")
class FinancePermissionTests(TestCase):
    def setUp(self):
        self.owner, self.business, self.branch, self.plan = full_workspace()
        self.position = JobPosition.objects.create(
            business_entity=self.business, code="finance", title="Finance clerk")
        self.staff = get_user_model().objects.create_user(
            username="finance-clerk", email="finance@example.test", store=self.branch)
        self.member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.business, user=self.staff, created_by=self.owner, restricted_login=True)
        UserStoreAssignment.objects.create(user=self.staff, store=self.branch)
        PersonnelPositionAssignment.objects.create(membership=self.member, position=self.position)
        self.url = reverse("organization:position_pages", args=[self.business.pk, self.position.pk])
        self.personal = reverse("organization:personnel_pages", args=[self.business.pk, self.member.pk])
        self.login(self.owner)

    def login(self, user):
        self.client.force_login(user)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})

    def rows(self, url=None):
        response = self.client.get(url or self.url)
        self.assertEqual(response.status_code, 200)
        return response, {r["key"]: r for r in response.context["payload"]["rows"] if r["key"] in PAGES}

    def submit(self, url, response, changes, expected=302):
        result = self.client.post(url, {"snapshot": response.context["snapshot"],
            "changes": json.dumps(changes), "confirm": "yes"})
        self.assertEqual(result.status_code, expected)

    def test_owner_can_assign_all_four_pages_without_auto_granting_writes(self):
        response, rows = self.rows()
        self.assertEqual(set(rows), set(PAGES))
        changes = {}
        for key, row in rows.items():
            self.assertEqual(row["reason"], "")
            self.assertEqual({a["key"] for a in row["actions"] if a["available"]}, actions_for_page(key))
            self.assertTrue(all(a["sensitive"] for a in row["actions"]))
            self.assertEqual(row["value"], "deny")
            changes[key] = {key: "allow", **{
                a["key"]: "allow" if a["base"] else "deny" for a in row["actions"]}}
        self.submit(self.url, response, changes)
        self.assertEqual(self.position.page_grants.filter(is_allowed=True).count(), 4)
        self.assertEqual(self.position.capability_grants.filter(is_active=True).count(), 4)
        self.login(self.staff)
        for route in PAGES.values():
            self.assertEqual(self.client.get(reverse(route)).status_code, 200)
        revision = self.client.session[KEY]["revision"]
        for route in ("treasury:fund", "treasury:expense_review",
                      "obligations:settle", "obligations:collect"):
            self.assertEqual(self.client.post(reverse(route), {"workspace_revision": revision}).status_code, 403)

    def test_personnel_exception_can_assign_reviewed_view_and_explicit_action(self):
        response, rows = self.rows(self.personal)
        key = "obligations.payables"
        row = rows[key]
        self.assertEqual(row["reason"], "")
        changes = {key: {key: "allow", **{
            a["key"]: "allow" if a["base"] or a["key"].endswith(".set_due") else "deny"
            for a in row["actions"]}}}
        self.submit(self.personal, response, changes)
        self.assertEqual(self.position.page_grants.count(), 0)
        self.login(self.staff)
        result = self.client.get(reverse("obligations:payables"))
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.context["can_due"])
        self.assertFalse(result.context["can_settle"])
        self.assertEqual(self.client.get(reverse("obligations:receivables")).status_code, 403)

    def test_disabled_feature_page_routes_and_base_capability_stay_locked(self):
        with override_settings(ERP_TREASURY_ENABLED=False):
            _, rows = self.rows()
            self.assertTrue(all(row["reason"] == "Awaiting activation" for row in rows.values()))
        with override_settings(ERP_OBLIGATIONS_ENABLED=False):
            _, rows = self.rows()
            self.assertEqual(rows["treasury.funds"]["reason"], "")
            self.assertEqual(rows["obligations.payables"]["reason"], "Awaiting activation")
        ResourceCapability.objects.filter(resource__module_id=TREASURY,
            resource__code="funds", action__code="view").update(is_active=False)
        PageRoute.objects.filter(page_id="obligations.receivables", route_name="obligations:collect").delete()
        response, rows = self.rows()
        self.assertEqual(rows["treasury.funds"]["reason"], "Awaiting activation")
        self.assertEqual(rows["obligations.receivables"]["reason"], "Awaiting activation")
        self.assertEqual(rows["treasury.expenses"]["reason"], "")
        self.assertEqual(rows["obligations.payables"]["reason"], "")
        self.submit(self.url, response, {"treasury.funds": {"treasury.funds": "allow"}}, expected=400)
        self.assertFalse(self.position.page_grants.exists())

    def test_plan_and_business_suspension_remain_enforced(self):
        self.plan.modules.remove(OBLIGATIONS)
        _, rows = self.rows()
        self.assertEqual(rows["treasury.funds"]["reason"], "")
        self.assertEqual(rows["obligations.payables"]["reason"], "Upgrade required")
        self.plan.modules.add(OBLIGATIONS)
        BusinessSubscription.objects.get(business=self.business).suspended_modules.add(TREASURY)
        _, rows = self.rows()
        self.assertTrue(all(row["reason"] == "Unavailable" for row in rows.values()))
        self.assertFalse(self.position.page_grants.exists())
