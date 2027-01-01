"""Permission-editor to live catalog integration on the ERP database."""
from django.test import TestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse

from apps.core import test_catalog_products_pilot as fixtures
from apps.organization.models import PersonnelCapabilityOverride


@override_settings(ERP_CATALOG_PRODUCTS_PILOT_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
@skipUnlessDBFeature("has_select_for_update")
class PersonnelActionEditorTests(TestCase):
    MODULE = "aes.retail.inventory"
    grant_action = fixtures.CatalogProductsPilotTests.grant_action
    make_product = fixtures.CatalogProductsPilotTests.make_product
    choose = fixtures.CatalogProductsPilotTests.choose

    def setUp(self):
        fixtures.CatalogProductsPilotTests.setUp(self)
        self.editor_url = reverse("organization:personnel_actions", args=[
            self.business.pk, self.member.pk,
        ])
        self.create_url = reverse("catalog:product_create")
        self.create_capability = self.capabilities["create"]
        self.create_field = f"capability_{self.create_capability.pk}"

    def review(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.editor_url)
        self.assertContains(response, "Access exceptions")
        self.assertContains(response, "Create products")
        form = response.context["form"]
        return {
            "snapshot": form.initial["snapshot"],
            **{name: form.fields[name].initial for name in form.action_fields.values()},
        }

    def change(self, decision):
        data = self.review()
        data[self.create_field] = decision
        self.assertEqual(self.client.post(self.editor_url, data).status_code, 302)

    def test_allow_extra_action_without_changing_position_then_inherit(self):
        self.choose()
        self.assertEqual(self.client.get(self.create_url).status_code, 403)
        self.change("allow")
        self.assertEqual(self.member.capability_overrides.get(
            capability=self.create_capability,
        ).decision, "allow")
        self.assertFalse(self.position.capability_grants.filter(
            capability=self.create_capability, is_active=True,
        ).exists())
        self.choose()
        self.assertEqual(self.client.get(self.create_url).status_code, 200)
        self.change("inherit")
        self.assertFalse(self.member.capability_overrides.exists())
        self.choose()
        self.assertEqual(self.client.get(self.create_url).status_code, 403)

    def test_deny_overrides_position_grant_and_allow_cannot_bypass_page(self):
        self.grant_action("create")
        self.choose()
        self.assertEqual(self.client.get(self.create_url).status_code, 200)
        self.change("deny")
        self.choose()
        self.assertEqual(self.client.get(self.create_url).status_code, 403)
        self.change("allow")
        self.catalog_grant.delete()
        self.choose()
        self.assertEqual(self.client.get(self.create_url).status_code, 403)

    def test_nonowner_and_foreign_scope_denied(self):
        for actor in (self.admin, self.staff, self.platform):
            self.client.force_login(actor)
            self.assertEqual(self.client.get(self.editor_url).status_code, 403)
            self.assertEqual(self.client.post(self.editor_url, {}).status_code, 403)
        self.client.force_login(self.owner)
        wrong_business = reverse("organization:personnel_actions", args=[
            self.other.pk, self.member.pk,
        ])
        self.assertEqual(self.client.get(wrong_business).status_code, 403)
        self.assertFalse(self.member.capability_overrides.exists())

    def test_stale_or_duplicate_selection_is_rejected(self):
        data = self.review()
        self.change("allow")
        data[self.create_field] = "deny"
        response = self.client.post(self.editor_url, data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        data = self.review()
        data[self.create_field] = ["allow", "deny"]
        response = self.client.post(self.editor_url, data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertEqual(self.member.capability_overrides.get().decision, "allow")

    def test_position_change_invalidates_review(self):
        data = self.review()
        self.grant_action("create")
        data[self.create_field] = "deny"
        response = self.client.post(self.editor_url, data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertFalse(self.member.capability_overrides.exists())

    def test_unavailable_overrides_preserved_and_unknown_selection_rejected(self):
        cap = self.capabilities["update"]
        PersonnelCapabilityOverride.objects.create(
            membership=self.member, capability=cap, decision="deny",
        )
        cap.is_active = False
        cap.save(update_fields=["is_active"])
        data = self.review()
        unavailable = f"capability_{cap.pk}"
        self.assertNotIn(unavailable, data)
        data[unavailable] = "allow"
        response = self.client.post(self.editor_url, data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.change("allow")
        self.assertEqual(self.member.capability_overrides.get(capability=cap).decision, "deny")

    def test_page_and_action_editors_are_connected(self):
        self.client.force_login(self.owner)
        position_pages = reverse("organization:position_pages", args=[
            self.business.pk, self.position.pk,
        ])
        position_actions = reverse("organization:position_capabilities", args=[
            self.business.pk, self.position.pk,
        ])
        personnel_pages = reverse("organization:personnel_pages", args=[
            self.business.pk, self.member.pk,
        ])
        for current, destination in (
            (position_pages, position_actions),
            (position_actions, position_pages),
            (personnel_pages, self.editor_url),
            (self.editor_url, personnel_pages),
        ):
            self.assertContains(self.client.get(current), destination)
