"""Exercise the live URL, session selector, and inventory data scope."""

from decimal import Decimal

from django.db import connection
from django.test import TestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse

from apps.accounts.models import UserStoreAssignment
from apps.catalog.models import Category, Product, ProductVariant, UnitOfMeasurement
from apps.inventory.models import StockLevel
from apps.stores.business_workspace_session import KEY
from apps.stores.models import Store, Warehouse
from apps.stores.workspace import KEY as LEGACY_KEY

from . import test_combined_authorization_integration as fixtures
from .models import PageRoute


@override_settings(
    ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=True,
    OTP_LOGIN_INTEGRATION_ENABLED=False,
    ERP_BUSINESS_WORKSPACE_ENABLED=False,
)
@skipUnlessDBFeature("has_select_for_update")
class InventoryOverviewPilotTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        if connection.vendor != "mysql":
            self.skipTest("MySQL or MariaDB required.")

        fixtures.CombinedAuthorizationIntegrationTests.setUp(self)
        PageRoute.objects.update_or_create(
            route_name="inventory:overview",
            slug="",
            defaults={"page": self.page},
        )

        self.owner.store = self.branch
        self.owner.save(update_fields=["store"])
        UserStoreAssignment.objects.update_or_create(
            user=self.owner, store=self.branch, defaults={"is_active": True},
        )

        self.sibling = Store.objects.create(
            name="Pilot sibling branch", code="PILSIB", business_entity=self.business,
        )
        self.sibling_warehouse = Warehouse.objects.create(
            store=self.sibling, name="Pilot sibling warehouse",
            code="PILSIB-WH", is_default=True,
        )
        UserStoreAssignment.objects.create(
            user=self.staff, store=self.sibling, is_active=True,
        )

        category = Category.objects.create(name="Pilot category", code="PILOT")
        unit = UnitOfMeasurement.objects.create(name="Pilot unit", abbreviation="pu")
        product = Product.objects.create(
            business_entity=self.business, name="Pilot local product",
            category=category, base_unit=unit,
        )
        self.variant = ProductVariant.objects.create(
            product=product, sku="PIL-LOCAL", selling_price=10,
            cost_price=5, is_default=True,
        )
        StockLevel.objects.create(warehouse=self.warehouse, variant=self.variant, quantity=3)
        StockLevel.objects.create(warehouse=self.sibling_warehouse, variant=self.variant, quantity=91)

        foreign = Product.objects.create(
            business_entity=self.other, name="Pilot foreign product",
            category=category, base_unit=unit,
        )
        foreign_variant = ProductVariant.objects.create(
            product=foreign, sku="PIL-FOREIGN", selling_price=10, is_default=True,
        )
        # A corrupt historical level must not reveal another tenant's catalog.
        StockLevel.objects.create(warehouse=self.warehouse, variant=foreign_variant, quantity=75)

        self.url = reverse("inventory:overview")
        self.switch = reverse("stores:workspace_switch")

    def choose(self, user=None, branch=None):
        if user is None:
            user = self.staff
        if branch is None:
            branch = self.branch
        self.client.force_login(user)
        response = self.client.post(self.switch, {"branch": str(branch.pk)})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session[KEY]["branch_id"], branch.pk)
        self.assertEqual(self.client.session[KEY]["business_id"], branch.business_entity_id)

    def assert_quantity(self, expected):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        rows = list(response.context["page_obj"].object_list)
        self.assertEqual([row.pk for row in rows], [self.variant.pk])
        self.assertEqual(rows[0].qty, Decimal(expected))
        self.assertContains(response, "Pilot local product")
        self.assertNotContains(response, "Pilot foreign product")
        self.assertNotContains(response, "Value (cost)")
        self.assertIn("no-store", response["Cache-Control"])

    @override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True)
    def test_business_only_context_does_not_authorize_inventory_until_branch_selected(self):
        self.client.force_login(self.staff)
        response = self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(self.client.session[KEY]["branch_id"])
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.switch, {"branch": self.branch.pk}).status_code, 302)
        self.assert_quantity("3")
        home = reverse("stores:business_workspace_home")
        response = self.client.get(home)
        self.assertIn(self.url, [card["href"] for card in response.context["launcher"]["available"]])
        self.assertNotContains(response, "Coming soon")
        store = reverse("stores:store_management")
        self.assertContains(response, "Open Store Management")
        self.assertContains(response, f'href="{store}"')
        self.assertNotIn(self.url, [item.get("href") for item in response.context["nav"]])
        response = self.client.get(store)
        self.assertContains(response, "All Applications")
        self.assertContains(response, f'href="{self.url}"')
        self.assertIn("no-store", response["Cache-Control"])
        self.assertNotIn(reverse("accounts:business_user_list"),
                         [item.get("href") for item in response.context["nav"]])
        response = self.client.get(self.url)
        self.assertIn(store, [item.get("href") for item in response.context["nav"]])
        self.assertEqual(self.client.post(self.switch, {"branch": ""}).status_code, 302)
        self.assertEqual(self.client.session[KEY]["business_id"], self.business.pk)
        self.assertRedirects(self.client.get(store), home, fetch_redirect_response=False)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_personnel_view_selected_branch_only(self):
        self.choose()
        self.assert_quantity("3")
        self.assertEqual(self.staff.store_id, self.branch.pk)

    def test_owner_view_uses_explicit_workspace(self):
        self.choose(self.owner)
        self.assert_quantity("3")

    def test_branch_switch_changes_stock_not_primary_assignment(self):
        self.choose()
        self.assert_quantity("3")
        first = self.client.session[KEY]["revision"]
        self.choose(branch=self.sibling)
        self.assertNotEqual(self.client.session[KEY]["revision"], first)
        self.assert_quantity("91")
        self.staff.refresh_from_db()
        self.assertEqual(self.staff.store_id, self.branch.pk)

    def test_missing_strict_workspace_denied_even_with_legacy_selection(self):
        self.client.force_login(self.staff)
        session = self.client.session
        session[LEGACY_KEY] = self.branch.pk
        session.save()
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_stock_filters_are_scoped_and_read_only(self):
        self.choose()
        foreign = Category.objects.create(name="Foreign only category", code="EXTCAT")
        Product.objects.filter(business_entity=self.other).update(category=foreign)
        local = self.variant.product.category_id
        response = self.client.get(self.url, {"category": local})
        self.assertContains(response, "Pilot category")
        self.assertNotContains(response, foreign.name)
        self.assertNotContains(response, "Adjust stock")
        self.assertFalse(response.context["toolbar"])
        row = response.context["page_obj"].object_list[0]
        self.assertIn("cost_price", row.get_deferred_fields())
        self.assertNotIn("value", vars(row))
        for value in (foreign.pk, "unknown", "9999999999999999999", [foreign.pk, local]):
            with self.subTest(category=value):
                self.assertEqual(self.client.get(self.url, {"category": value}).status_code, 403)

    def test_other_branch_and_warehouse_query_rejected(self):
        self.choose()
        for params in (
            {"store": self.sibling.pk},
            {"warehouse": self.sibling_warehouse.pk},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(self.url, params).status_code, 403)
        self.assertEqual(
            self.client.get(self.url + f"?store={self.branch.pk}&store={self.sibling.pk}").status_code,
            403,
        )

    def test_foreign_switch_does_not_change_context(self):
        self.choose()
        old = dict(self.client.session[KEY])
        response = self.client.post(self.switch, {"branch": self.other_branch.pk})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.session[KEY], old)

    def test_reset_clears_operational_selection(self):
        self.choose()
        response = self.client.post(self.switch, {"branch": ""})
        self.assertEqual(response.status_code, 302)
        self.assertNotIn(KEY, self.client.session)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_owner_setup_selection_cannot_grant_operational_access(self):
        self.choose(self.owner)
        response = self.client.post(self.switch, {"branch": self.other_branch.pk})
        self.assertEqual(response.status_code, 302)
        self.assertNotIn(KEY, self.client.session)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_page_grant_revocation_denied(self):
        self.choose()
        self.page_grant.delete()
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_action_grant_revocation_denied(self):
        self.choose()
        self.grant.delete()
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_paused_subscription_denied_even_for_owner(self):
        self.choose(self.owner)
        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_unsynchronized_route_denied(self):
        self.choose()
        PageRoute.objects.filter(route_name="inventory:overview").delete()
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_platform_administrator_denied(self):
        self.client.force_login(self.platform)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_post_not_authorized(self):
        self.choose()
        self.assertEqual(self.client.post(self.url, {}).status_code, 403)

    @override_settings(ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=False)
    def test_disabled_pilot_retains_legacy_personnel_boundary(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_legacy_stock_read_uses_canonical_overview_and_selected_workspace(self):
        self.choose(branch=self.sibling)
        alias = reverse("accounts:branch_records", args=["inventory"])
        response = self.client.get(reverse("accounts:my_permissions"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["branch"].pk, self.sibling.pk)
        links = [link["href"].partition("?")[0] for link in response.context["nav"]
                 if link["type"] == "link"]
        self.assertEqual(links.count(self.url), 1)
        self.assertNotIn(alias, links)
        self.assertRedirects(self.client.get(alias, {"branch": self.sibling.pk}),
                             self.url, fetch_redirect_response=False)
        self.assertEqual(self.client.get(alias, {"branch": self.branch.pk}).status_code, 403)

        self.page_grant.delete()
        response = self.client.get(reverse("accounts:my_permissions"))
        links = [link["href"].partition("?")[0] for link in response.context["nav"]
                 if link["type"] == "link"]
        self.assertNotIn(self.url, links)
        self.assertNotIn(alias, links)
        self.assertEqual(self.client.get(alias, {"branch": self.sibling.pk}).status_code, 403)
