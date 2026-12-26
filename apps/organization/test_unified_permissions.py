import json
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core import test_catalog_products_pilot as fixtures
from .models import PersonnelCapabilityOverride


@override_settings(ERP_UNIFIED_PERMISSIONS_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True,
                   ERP_CATALOG_PRODUCTS_PILOT_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
class UnifiedPermissionTests(TestCase):
    MODULE = "aes.retail.inventory"
    make_product = fixtures.CatalogProductsPilotTests.make_product
    grant_action = fixtures.CatalogProductsPilotTests.grant_action

    def setUp(self):
        fixtures.CatalogProductsPilotTests.setUp(self)
        self.grant_action("update")
        self.client.force_login(self.owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.url = reverse("organization:position_pages", args=[self.business.pk, self.position.pk])
        self.member_url = reverse("organization:personnel_pages", args=[self.business.pk, self.member.pk])

    def payload(self, url=None, decision="deny", **actions):
        response = self.client.get(url or self.url)
        self.assertContains(response, "Review changes")
        data = response.context["payload"]
        page = next(r for r in data["rows"] if r["key"] == "catalog.products")
        self.assertFalse(page["reason"])
        changes = {a["key"]: actions.get(a["key"].split(".")[-1], "inherit" if data["personal"] else "deny")
                   for a in page["actions"] if a["available"]}
        self.assertIn("aes.retail.catalog.products.update", changes)
        changes[page["key"]] = decision
        return {"changes": json.dumps({page["key"]: changes}), "confirm": "yes",
                "snapshot": response.context["snapshot"]}

    def test_removal_and_view_only_reactivation(self):
        alias = reverse("organization:position_capabilities", args=[self.business.pk, self.position.pk])
        self.assertContains(self.client.get(alias), "Review changes")
        self.assertEqual(self.client.post(self.url, self.payload(update="allow")).status_code, 302)
        self.catalog_grant.refresh_from_db()
        self.assertFalse(self.catalog_grant.is_allowed)
        self.assertFalse(self.position.capability_grants.filter(
            capability__in=self.capabilities.values(), is_active=True).exists())
        self.grant.refresh_from_db()
        self.assertTrue(self.grant.is_active)
        payload = self.payload(decision="allow", view="allow")
        self.assertEqual(self.client.post(self.url, payload).status_code, 302)
        self.assertEqual(list(self.position.capability_grants.filter(
            capability__in=self.capabilities.values(), is_active=True).values_list(
                "capability_id", flat=True)), [self.capabilities["view"].pk])

    def test_stale_or_tampered_input_is_rejected(self):
        stale = self.payload()
        self.grant_action("create")
        self.assertEqual(self.client.post(self.url, stale).status_code, 400)
        for data in (self.payload(decision="allow", update="allow"),
                     self.payload(decision="allow", view="allow", update_cost="allow"),
                     {**self.payload(), "changes": '{"settings.invoice_series":{}}'},
                     {**self.payload(), "confirm": "no"}):
            self.assertEqual(self.client.post(self.url, data).status_code, 400)
        self.catalog_grant.refresh_from_db()
        self.assertTrue(self.catalog_grant.is_allowed)

    def test_secondary_write_failure_rolls_back_page(self):
        data = self.payload()
        with patch("apps.organization.unified_permissions.set_position_capability",
                   side_effect=ValidationError("Cannot apply")):
            self.assertEqual(self.client.post(self.url, data).status_code, 400)
        self.catalog_grant.refresh_from_db()
        self.assertTrue(self.catalog_grant.is_allowed)

    def test_individual_exceptions_are_separate(self):
        data = self.payload(self.member_url, decision="allow", view="allow", create="allow")
        self.assertEqual(self.client.post(self.member_url, data).status_code, 302)
        self.assertEqual(self.client.post(self.url, self.payload()).status_code, 302)
        self.assertTrue(PersonnelCapabilityOverride.objects.filter(
            membership=self.member, capability=self.capabilities["create"], decision="allow").exists())
        data = self.payload(self.member_url)
        self.assertEqual(self.client.post(self.member_url, data).status_code, 302)
        self.assertFalse(self.member.capability_overrides.filter(decision="allow").exists())

    def test_other_business_cannot_edit(self):
        url = reverse("organization:position_pages", args=[self.other.pk, self.position.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
