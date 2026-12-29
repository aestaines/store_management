from io import StringIO


from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.catalog.models import Brand, Category, Subcategory, UnitOfMeasurement, UnitConversion, Product
from apps.catalog.secure_products import SecureProductForm
from apps.catalog.services import conversion_factor
from . import test_inventory_overview_pilot as fixtures
from .action_registry import CATALOG, CONFIG_ACTIONS
from .entitlements import deployment_catalog, required_modules
from .models import CapabilityAction, ModuleResource, PageRoute, RegisteredPage, ResourceCapability
from .page_registry import BY_KEY
from .page_action_registry import page_for_action
from .catalog_config import PAGES


@override_settings(ERP_CATALOG_CONFIG_ENABLED=True, ERP_CATALOG_PRODUCTS_PILOT_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True,
                   OTP_LOGIN_INTEGRATION_ENABLED=False)
class CatalogConfigurationTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules(CATALOG, deployment_catalog()))
        self.pages, self.caps = {}, {}
        for key in PAGES:
            definition = BY_KEY[key]
            page, _ = RegisteredPage.objects.update_or_create(
                key=key, defaults={"module_id": definition.module, "label": definition.label, "is_active": True})
            for name in definition.routes:
                PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
            self.pages[key] = page
        for contract in CONFIG_ACTIONS:
            resource, _ = ModuleResource.objects.get_or_create(
                module_id=contract.module, code=contract.resource, defaults={"name": contract.resource})
            action, _ = CapabilityAction.objects.get_or_create(
                code=contract.action, defaults={"name": contract.action})
            cap, _ = ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
            self.caps[contract.resource, contract.action] = (cap, page_for_action(contract.key))
        self.enter(self.staff)
        self.local = Category.objects.create(business_entity=self.business, name="Fresh local", code="FR")
        self.foreign = Category.objects.create(business_entity=self.other, name="Private goods", code="PG")

    def enter(self, user):
        self.client.force_login(user)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})

    def allow(self, resource, action="view"):
        cap, key = self.caps[resource, action]
        JobPositionPageAccess.objects.update_or_create(
            position=self.position, page=self.pages[key], defaults={"is_allowed": True})
        return JobPositionCapability.objects.create(position=self.position, capability=cap)

    def tokens(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.content[:300])
        return dict(workspace_revision=response.context["revision"], version=response.context["version"])

    def test_business_scope_and_category_creation(self):
        url = reverse("catalog:category_list")
        add = reverse("catalog:category_create")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("categories")
        self.assertContains(self.client.get(reverse("stores:store_management")), url)
        self.assertContains(self.client.get(url), self.local.name)
        self.assertNotContains(self.client.get(url), self.foreign.name)
        self.assertEqual(self.client.get(add).status_code, 403)
        self.allow("categories", "create")
        data = dict(self.tokens(add), name=self.foreign.name, code="pg")
        self.assertEqual(self.client.post(add, dict(data, business_entity=self.other.pk)).status_code, 403)
        self.assertEqual(self.client.post(add, data).status_code, 302)
        self.assertTrue(Category.objects.filter(business_entity=self.business, code="PG").exists())
        self.assertEqual(self.client.post(add, dict(data, name="Second")).status_code, 200)
        self.allow("categories", "update")
        self.assertEqual(self.client.get(reverse("catalog:category_edit", args=[self.foreign.pk])).status_code, 404)

    def test_subcategory_parent_and_usage(self):
        for key in ("categories", "subcategories"):
            self.allow(key)
        self.allow("subcategories", "create")
        add = reverse("catalog:subcategory_create")
        data = dict(self.tokens(add), name="Vegetables", category=self.foreign.pk)
        self.assertEqual(self.client.post(add, data).status_code, 200)
        self.assertFalse(Subcategory.objects.filter(name="Vegetables").exists())
        self.assertEqual(self.client.post(add, dict(data, category=self.local.pk)).status_code, 302)
        self.allow("categories", "status")
        self.allow("categories", "delete")
        page = self.client.get(reverse("catalog:category_list"))
        tokens = dict(workspace_revision=page.context["revision"], version=page.context["page_obj"][0].token)
        for op in ("toggle", "delete"):
            url = reverse("catalog:category_" + op, args=[self.local.pk])
            self.assertEqual(self.client.post(url, tokens).status_code, 302)
            self.local.refresh_from_db()
            self.assertTrue(self.local.is_active)

    def test_brand_status_and_revoked_grant(self):
        self.allow("brands")
        grant = self.allow("brands", "create")
        add = reverse("catalog:brand_create")
        data = dict(self.tokens(add), name="Acme")
        self.assertEqual(self.client.post(add, data).status_code, 302)
        brand = Brand.objects.get(business_entity=self.business, name="Acme")
        grant.delete()
        self.assertEqual(self.client.post(add, dict(data, name="New")).status_code, 403)
        self.allow("brands", "status")
        page = self.client.get(reverse("catalog:brand_list"))
        tokens = dict(workspace_revision=page.context["revision"], version=page.context["page_obj"][0].token)
        toggle = reverse("catalog:brand_toggle", args=[brand.pk])
        self.assertEqual(self.client.post(toggle, tokens).status_code, 302)
        self.assertEqual(self.client.post(toggle, tokens).status_code, 403)
        brand.refresh_from_db()
        self.assertFalse(brand.is_active)

    def test_units_and_conversion_graph(self):
        for resource in ("units", "conversions"):
            self.allow(resource)
            self.allow(resource, "create")
        add = reverse("catalog:unit_create")
        for name, abbr in (("Case", "cs"), ("Piece", "pc")):
            data = dict(self.tokens(add), name=name, abbreviation=abbr)
            self.assertEqual(self.client.post(add, data).status_code, 302)
        case = UnitOfMeasurement.objects.get(business_entity=self.business, abbreviation="cs")
        piece = UnitOfMeasurement.objects.get(business_entity=self.business, abbreviation="pc")
        foreign = UnitOfMeasurement.objects.create(business_entity=self.other, name="Case", abbreviation="cs")
        url = reverse("catalog:conversion_create")
        data = dict(self.tokens(url), from_unit=case.pk, to_unit=piece.pk, factor="24")
        self.assertEqual(self.client.post(url, dict(data, from_unit=foreign.pk)).status_code, 200)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(conversion_factor(case, piece), 24)
        self.assertEqual(self.client.post(url, dict(data, from_unit=piece.pk, to_unit=case.pk)).status_code, 200)
        self.assertEqual(UnitConversion.objects.filter(from_unit=case).count(), 1)
        form = SecureProductForm(instance=Product(business_entity=self.business), variant=None, edit_cost=False)
        self.assertIn(piece, form.fields["base_unit"].queryset)
        self.assertNotIn(foreign, form.fields["purchase_unit"].queryset)
        self.assertNotIn(self.foreign, form.fields["category"].queryset)
        self.assertContains(self.client.get(reverse("catalog:conversion_list")), "Piece")
        kg = UnitOfMeasurement.objects.create(business_entity=self.business, name="Kilogram",
                                              abbreviation="kg", allow_decimal=True)

        def product_form(purchase):
            return SecureProductForm(
                dict(name="Boxed goods", category=self.local.pk, base_unit=piece.pk,
                     purchase_unit=purchase.pk, selling_unit=piece.pk, tax_type="vat",
                     selling_price="65", min_stock_level="0", reorder_level="0"),
                instance=Product(business_entity=self.business), variant=None, edit_cost=False)

        self.assertIn("purchase_unit", product_form(kg).errors)
        self.assertIn("purchase_unit", product_form(foreign).errors)
        valid = product_form(case)
        self.assertTrue(valid.is_valid(), valid.errors)
        product = valid.save()
        self.assertEqual(product.purchase_unit, case)
        self.assertEqual(product.base_unit, piece)
        page = self.client.get(reverse("catalog:conversion_list"))
        row = page.context["page_obj"][0]
        tokens = dict(workspace_revision=page.context["revision"], version=row.token)
        self.allow("conversions", "delete")
        self.assertEqual(self.client.post(reverse("catalog:conversion_remove", args=[row.pk]), tokens).status_code, 302)
        self.assertTrue(UnitConversion.objects.filter(pk=row.pk).exists())

    def test_owned_category_hierarchy_and_required_expiry(self):
        self.local.require_expiry = True
        self.local.save()
        unit = UnitOfMeasurement.objects.create(name="Piece", abbreviation="pc", business_entity=self.business)
        child = Subcategory.objects.create(category=self.local, name="Local child")
        wrong = Subcategory.objects.create(category=self.foreign, name="Foreign child")
        legacy = Category.objects.create(name="Shared", code="SH")
        Product.objects.create(business_entity=self.business, category=legacy, base_unit=unit, name="Legacy")
        def make(category, sub):
            return SecureProductForm(
                dict(name="Milk", category=category.pk, subcategory=sub.pk,
                     base_unit=unit.pk, tax_type="vat", selling_price="50", min_stock_level="0", reorder_level="0"),
                instance=Product(business_entity=self.business), variant=None, edit_cost=False)
        self.assertIn("subcategory", make(self.local, wrong).errors)
        self.assertIn("category", make(legacy, child).errors)
        form = make(self.local, child)
        self.assertTrue(form.is_valid(), form.errors)
        product = form.save()
        self.assertTrue(product.track_batches and product.track_expiry)

    def test_expiry_backfill_scopes_and_preserves_optional_products(self):
        from importlib import import_module
        from types import SimpleNamespace
        from django.apps import apps
        from django.db import connection

        product = self.variant.product
        product.category = self.local
        product.save(update_fields=["category"])
        optional = Product.objects.create(name="Other", category=self.foreign, business_entity=self.other,
                                          base_unit=product.base_unit, track_batches=True)
        # Recreate a pre-migration category where existing products did not inherit tracking.
        Category.objects.filter(pk=self.local.pk).update(require_expiry=True)
        migrate = import_module("apps.catalog.migrations.0007_align_category_expiry").align_tracking
        migrate(apps, SimpleNamespace(connection=connection))
        product.refresh_from_db()
        optional.refresh_from_db()
        self.assertTrue(product.track_expiry and product.track_batches)
        self.assertTrue(optional.track_batches)
        self.assertFalse(optional.track_expiry)
        product.track_expiry = product.track_batches = False
        product.save(update_fields=["track_expiry", "track_batches"])
        product.refresh_from_db()
        self.assertTrue(product.track_expiry and product.track_batches)

    def test_preview(self):
        out = StringIO()
        call_command("prepare_catalog_config", stdout=out)
        self.assertIn("5 pages, 24 actions, 0 changes. No grants assigned.", out.getvalue())
