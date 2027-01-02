"""Catalog management convenience surfaces preserve the existing owner and SKU boundaries."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse

from apps.accounts.models import BusinessEntityStaffMembership, UserStoreAssignment
from apps.catalog.models import Category, Product, ProductBarcode, ProductVariant, UnitOfMeasurement
from apps.core.action_registry import CATALOG, COMMERCE
from apps.core.models import ResourceCapability
from apps.core.test_sidebar import FULL_WORKSPACE, full_workspace
from apps.customers.models import CustomerCatalogListing, CustomerStorefront
from apps.inventory.models import StockMovement
from apps.organization.models import JobPosition, JobPositionCapability, JobPositionPageAccess, PersonnelPositionAssignment
from apps.stores.business_workspace_session import KEY
from apps.stores.models import Store
from .models import StorefrontOrdering


@override_settings(**{**FULL_WORKSPACE, "ERP_CUSTOMER_PORTAL_ENABLED": True,
                      "ERP_CUSTOMER_DISCOVERY_ENABLED": True, "ERP_COMMERCE_ENABLED": True,
                      "DEBUG": True, "APP_ENV": "test"})
@skipUnlessDBFeature("has_select_for_update")
class CatalogWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner, cls.business, cls.branch, cls.plan = full_workspace()
        cls.shop = CustomerStorefront.objects.create(business=cls.business, branch=cls.branch,
            display_name="Department Store", published=True)
        category = Category.objects.create(business_entity=cls.business, name="Shoes", code="SHOE")
        unit = UnitOfMeasurement.objects.create(business_entity=cls.business, name="Pair", abbreviation="pair")
        cls.product = Product.objects.create(business_entity=cls.business, name="Rubber Shoes",
                                             category=category, base_unit=unit)
        cls.standard = ProductVariant.objects.create(product=cls.product, name="Standard", sku="SHOES",
            is_default=True, selling_price=500, cost_price=250)
        cls.white = ProductVariant.objects.create(product=cls.product, name="White small", sku="SHOES-S-W",
            size="S", color="White", selling_price=600, cost_price=210)
        cls.other = Product.objects.create(business_entity=cls.business, name="Other shoes", category=category, base_unit=unit)
        cls.other_variant = ProductVariant.objects.create(product=cls.other, name="Standard",
            sku="OTHER", is_default=True, selling_price=500)

    def setUp(self):
        self.login(self.owner)
        self.bulk = reverse("catalog:variant_create", args=[self.product.pk]) + "?bulk=1"
        self.detail = reverse("catalog:product_detail", args=[self.product.pk])
        self.publish = reverse("customer_portal:storefront_publish")
        self.storefront = reverse("customer_portal:storefront")

    def login(self, user, branch=None):
        self.client.force_login(user)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": (branch or self.branch).pk})
        self.revision = self.client.session[KEY]["revision"]

    def payload(self, **kw):
        return {"sizes": "S, M", "colors": "White, Blue", "prefix": "SHOES", "selling_price": "500",
                "wholesale_price": "450", "workspace_revision": self.revision, "operation": "preview", **kw}

    def preview(self, **kw):
        result = self.client.post(self.bulk, self.payload(**kw))
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.context["preview"])
        return result

    def test_product_detail_groups_sections_into_accessible_tabs(self):
        response = self.client.get(self.detail)
        self.assertContains(response, 'id="product-detail-tabs" role="tablist"')
        html = response.content.decode()
        sections = {
            "overview": "Base unit (stock)",
            "variants": "Generate variants",
            "storefront": 'id="storefront-publication"',
            "pos-settings": 'id="posFeatured"',
            "media": 'id="marketing-video"',
            "unit-conversions": "Unit conversions for this product",
        }
        if response.context["can_inventory"]:
            sections["stock-by-location"] = "Stock by location"
        for section, content in sections.items():
            self.assertContains(response, f'aria-controls="{section}" aria-selected="')
            marker = f'<section id="{section}" data-product-pane role="tabpanel"'
            self.assertContains(response, marker, count=1)
            self.assertIn(content, html.split(marker, 1)[1].split("</section>", 1)[0])
        self.assertContains(response, 'aria-controls="overview" aria-selected="true"')
        self.assertContains(response, "product-detail-tabs.js")

    def test_bulk_preview_create_skips_existing_and_does_not_publish(self):
        self.assertContains(self.client.get(self.detail), "Generate variants")
        self.assertContains(self.client.get(self.bulk), "Preview combinations")
        result = self.preview(cost_price="220")
        self.assertEqual(result.context["new_count"], 3)
        self.assertEqual(self.product.variants.count(), 2)
        movements = StockMovement.objects.count()
        result = self.client.post(self.bulk, self.payload(operation="create", preview=result.context["preview"], cost_price="220"))
        self.assertRedirects(result, self.detail + "#variants")
        self.assertEqual(self.product.variants.count(), 5)
        blue = self.product.variants.get(size="M", color="Blue")
        self.assertEqual((blue.sku, blue.selling_price, blue.wholesale_price, blue.cost_price),
                         ("SHOES-M-BLUE", Decimal("500"), Decimal("450"), Decimal("220")))
        self.white.refresh_from_db()
        self.assertEqual(self.white.selling_price, Decimal("600"))
        self.assertEqual(StockMovement.objects.count(), movements)
        self.assertFalse(CustomerCatalogListing.objects.exists())
        self.assertFalse(ProductBarcode.objects.exists())
        self.assertEqual(self.preview().context["new_count"], 0)

    def test_preview_requires_unchanged_prices_and_variant_set(self):
        token = self.preview().context["preview"]
        response = self.client.post(self.bulk, self.payload(operation="create", preview=token, selling_price="100"))
        self.assertContains(response, "changed")
        self.assertEqual(self.product.variants.count(), 2)
        ProductVariant.objects.create(product=self.product, name="Small blue", sku="S-BLUE", size="S", color="Blue", selling_price=100)
        response = self.client.post(self.bulk, self.payload(operation="create", preview=token))
        self.assertContains(response, "changed")
        self.assertEqual(self.product.variants.count(), 3)

    def test_reject_collisions_duplicates_and_excessive_combinations(self):
        ProductBarcode.objects.create(variant=self.other_variant, code="SHOES-M-BLUE")
        self.assertContains(self.client.post(self.bulk, self.payload()), "already used")
        self.assertContains(self.client.post(self.bulk, self.payload(sizes="S, s")), "duplicate options")
        self.assertContains(self.client.post(self.bulk, self.payload(
            sizes=",".join(str(i) for i in range(11)), colors=",".join(str(i) for i in range(10)))), "at most 100")
        self.assertEqual(self.product.variants.count(), 2)

    def test_product_publication_reuses_owner_workflow_and_scopes_selection(self):
        response = self.client.get(self.detail)
        self.assertContains(response, "Online storefront")
        pub = response.context["publication"]
        data = {"workspace_revision": self.revision, "version": pub["version"], "product_id": self.product.pk,
                "price_mode": "retail", "operation": "publish"}
        self.assertEqual(self.client.post(self.publish, {**data, "items": [self.white.pk, self.other_variant.pk]}).status_code, 403)
        self.assertFalse(CustomerCatalogListing.objects.exists())
        result = self.client.post(self.publish, {**data, "selected_items": str(self.white.pk)})
        self.assertRedirects(result, self.detail + "#storefront-publication", fetch_redirect_response=False)
        row = CustomerCatalogListing.objects.get()
        self.assertEqual(row.variant_id, self.white.pk)
        self.assertTrue(row.published)
        self.assertEqual(row.price_mode, "retail")
        self.assertEqual(self.client.post(self.publish, {**data, "items": self.standard.pk}).status_code, 403)
        self.assertEqual(CustomerCatalogListing.objects.count(), 1)
        # Refresh the storefront version before removing the publication.
        pub = self.client.get(self.detail).context["publication"]
        result = self.client.post(self.publish, {**data, "version": pub["version"], "operation": "unpublish",
                                                 "items": self.white.pk})
        self.assertEqual(result.status_code, 302)
        row.refresh_from_db()
        self.assertFalse(row.published)

    def test_storefront_configure_uses_existing_ordering_route_and_branch(self):
        response = self.client.get(self.storefront)
        self.assertContains(response, "Storefront ordering settings")
        self.assertContains(response, 'name="return_to" value="storefront"')
        route = reverse("commerce:configure")
        data = {"workspace_revision": self.revision, "return_to": "storefront", "enabled": "on", "pickup": "on"}
        self.assertRedirects(self.client.post(route, data), self.storefront)
        self.assertTrue(StorefrontOrdering.objects.get(storefront=self.shop).enabled)
        self.assertEqual(self.client.post(route, {**data, "return_to": "https://example.test"}).status_code, 403)
        self.assertRedirects(self.client.post(route, {**data, "enabled": ""}), self.storefront)
        self.assertFalse(StorefrontOrdering.objects.get(storefront=self.shop).enabled)
        other = Store.objects.create(business_entity=self.business, name="Other branch", code="OTHER")
        self.login(self.owner, other)
        response = self.client.get(self.storefront)
        self.assertContains(response, "workspace switcher")
        self.assertNotContains(response, 'name="return_to"')
        self.assertEqual(self.client.post(route, {**data, "workspace_revision": self.revision}).status_code, 403)

    def test_staff_can_generate_only_with_create_grant_not_publish_or_enter_cost(self):
        staff = get_user_model().objects.create_user(username="catalog-staff", email="catalog@example.test", store=self.branch)
        member = BusinessEntityStaffMembership.objects.create(business_entity=self.business, user=staff,
            created_by=self.owner, restricted_login=True)
        UserStoreAssignment.objects.create(user=staff, store=self.branch)
        position = JobPosition.objects.create(business_entity=self.business, code="catalog", title="Catalog staff")
        PersonnelPositionAssignment.objects.create(membership=member, position=position)
        JobPositionPageAccess.objects.create(position=position, page_id="catalog.products", is_allowed=True)
        def grant(resource, code):
            cap = ResourceCapability.objects.get(resource__module_id=CATALOG, resource__code=resource, action__code=code)
            JobPositionCapability.objects.create(position=position, capability=cap)
        grant("products", "view")
        self.login(staff)
        self.assertEqual(self.client.get(self.bulk).status_code, 403)
        grant("variants", "create")
        self.assertContains(self.client.get(self.bulk), "Preview combinations")
        self.assertNotContains(self.client.get(self.bulk), 'name="cost_price"')
        self.assertEqual(self.client.post(self.bulk, self.payload(cost_price="1")).status_code, 403)
        token = self.preview().context["preview"]
        self.assertRedirects(self.client.post(self.bulk, self.payload(operation="create", preview=token)), self.detail + "#variants")
        self.assertEqual(self.product.variants.get(size="M", color="Blue").cost_price, 0)
        staff_detail = self.client.get(self.detail)
        self.assertNotContains(staff_detail, "Online storefront")
        for section in ("storefront", "pos-settings", "media", "stock-by-location"):
            self.assertNotContains(staff_detail, f'aria-controls="{section}"')
            self.assertNotContains(staff_detail, f'id="{section}" data-product-pane')
        self.assertEqual(self.client.post(self.publish, {}).status_code, 403)
        self.assertEqual(self.client.get(self.storefront).status_code, 403)
        self.assertEqual(self.client.post(reverse("commerce:configure"), {
            "workspace_revision": self.revision, "enabled": "on", "pickup": "on", "return_to": "storefront"}).status_code, 403)

    def test_plan_removal_hides_ordering_but_keeps_catalog_publication(self):
        self.plan.modules.remove(COMMERCE)
        response = self.client.get(self.storefront)
        self.assertContains(response, "Online ordering settings are unavailable")
        self.assertNotContains(response, 'name="return_to"')
        self.assertContains(self.client.get(self.detail), "Online storefront")
        self.assertEqual(self.client.post(reverse("commerce:configure"), {
            "workspace_revision": self.revision, "enabled": "on", "pickup": "on", "return_to": "storefront"}).status_code, 403)
