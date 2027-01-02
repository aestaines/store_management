"""HTTP integration checks for the actual product catalog routes."""
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse

from apps.accounts.models import UserStoreAssignment
from apps.catalog.models import Category, Product, ProductVariant, UnitOfMeasurement
from apps.inventory.models import StockLevel
from apps.organization.models import (
    JobPositionCapability, JobPositionPageAccess, PersonnelCapabilityOverride,
)
from apps.stores.business_workspace_session import KEY

from . import test_combined_authorization_integration as fixtures
from .action_registry import CATALOG
from .entitlements import deployment_catalog, required_modules
from .page_registry import BY_KEY
from .models import (
    CapabilityAction, ModuleResource, PageRoute, RegisteredModule, RegisteredPage,
    ResourceCapability,
)


@override_settings(
    ERP_CATALOG_PRODUCTS_PILOT_ENABLED=True,
    OTP_LOGIN_INTEGRATION_ENABLED=False,
    ERP_BUSINESS_WORKSPACE_ENABLED=False,
)
@skipUnlessDBFeature("has_select_for_update")
class CatalogProductsPilotTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        if connection.vendor != "mysql":
            self.skipTest("MySQL or MariaDB required.")
        fixtures.CombinedAuthorizationIntegrationTests.setUp(self)
        self.plan.modules.add(*required_modules(CATALOG, deployment_catalog()))
        module = RegisteredModule.objects.get(pk=CATALOG)
        self.catalog_page, _ = RegisteredPage.objects.update_or_create(
            key="catalog.products", defaults={"module": module, "label": "Products", "is_active": True},
        )
        self.catalog_grant = JobPositionPageAccess.objects.create(
            position=self.position, page=self.catalog_page, is_allowed=True,
        )
        resource, _ = ModuleResource.objects.get_or_create(
            module=module, code="products", defaults={"name": "Products"},
        )
        self.capabilities = {}
        for code in ("view", "create", "update", "view_cost", "update_cost", "activate", "deactivate"):
            action, _ = CapabilityAction.objects.get_or_create(code=code, defaults={"name": code.title()})
            cap, _ = ResourceCapability.objects.get_or_create(resource=resource, action=action)
            self.capabilities[code] = cap
        self.grant_action("view")
        for name in ("product_list", "product_detail", "product_create", "product_edit", "product_toggle"):
            PageRoute.objects.update_or_create(
                route_name=f"catalog:{name}", slug="", defaults={"page": self.catalog_page},
            )
        self.owner.store = self.branch
        self.owner.save(update_fields=["store"])
        UserStoreAssignment.objects.update_or_create(
            user=self.owner, store=self.branch, defaults={"is_active": True},
        )
        self.category = Category.objects.create(name="Catalog pilot category", code="CPLT")
        self.unit = UnitOfMeasurement.objects.create(name="Catalog pilot unit", abbreviation="cpu")
        self.product = self.make_product(self.business, "Local catalog item")
        self.foreign = self.make_product(self.other, "Foreign catalog item")

    def make_product(self, business, name):
        product = Product.objects.create(
            business_entity=business, name=name, category=self.category, base_unit=self.unit,
        )
        ProductVariant.objects.create(
            product=product, sku="CAT-PILOT-001", selling_price=25,
            cost_price=Decimal("18.4321"), is_default=True,
        )
        return product

    def grant_action(self, code):
        return JobPositionCapability.objects.create(
            position=self.position, capability=self.capabilities[code], is_active=True,
        )

    def choose(self, user=None):
        self.client.force_login(user or self.staff)
        response = self.client.post(reverse("stores:workspace_switch"), {"branch": str(self.branch.pk)})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session[KEY]["business_id"], self.business.pk)

    def url(self, name="product_list", product=None):
        return reverse(f"catalog:{name}", args=[product.pk] if product else [])

    def form_data(self, **values):
        data = {
            "workspace_revision": self.client.session[KEY]["revision"],
            "name": "Catalog pilot created", "category": str(self.category.pk),
            "base_unit": str(self.unit.pk), "tax_type": "vat",
            "sku": "CAT-NEW-001", "selling_price": "65",
            "min_stock_level": "0", "reorder_level": "0",
        }
        data.update(values)
        return data

    def test_base_unit_correction(self):
        self.choose(self.owner)
        grams = UnitOfMeasurement.objects.create(name="Grams", abbreviation="gram", business_entity=self.business)
        url = self.url("product_edit", self.product)
        version = self.client.get(url).context["version"]
        data = self.form_data(base_unit=grams.pk, cost_price="0.03", version=version)
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertEqual(self.client.post(url, dict(data, confirm_unit="on")).status_code, 302)
        self.product.refresh_from_db()
        self.assertEqual(self.product.base_unit, grams)
        StockLevel.objects.create(warehouse=self.warehouse, variant=self.product.default_variant, quantity=50)
        page = self.client.get(url)
        self.assertContains(page, "stock balance")
        self.assertNotIn("base_unit", page.context["form"].fields)
        data.update(base_unit=self.unit.pk, version=page.context["version"], confirm_unit="on")
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.product.refresh_from_db()
        self.assertEqual(self.product.base_unit, grams)

    def test_recipe_catalog_editor(self):
        self.choose()
        self.grant_action("update")
        drink = Product.objects.create(business_entity=self.business, name="Latte", category=self.category,
                                       base_unit=self.unit, made_to_order=True, menu_groups=[
                                           {"name": "Size", "mode": "one", "choices": [{"name": "Large", "price": "10.00"}]}])
        ProductVariant.objects.create(product=drink, sku="LATTE", selling_price=50, is_default=True)
        detail = self.url("product_detail", drink)
        edit = self.url("product_edit", drink)
        page = self.client.get(detail)
        self.assertContains(page, 'id="recipe"')
        self.assertNotContains(page, "Foreign catalog item")
        self.assertNotContains(page, "18.4321")
        data = dict(operation="recipe", workspace_revision=self.form_data()["workspace_revision"],
                    version=page.context["pos_version"], ingredient=self.foreign.default_variant.pk,
                    amount="1", condition="0")
        self.client.post(edit, data)
        self.assertFalse(drink.recipe.exists())
        v = self.product.default_variant
        self.client.post(edit, dict(data, ingredient=[v.pk, v.pk], amount=["18", "9"], condition=["0", "1"]))
        self.assertEqual(drink.recipe.count(), 2)
        self.assertEqual(drink.recipe.get(choice="Large").quantity, 9)
        from apps.core.lifecycle import reason
        self.assertIn("recipes", reason(v))
        from apps.catalog import fulfillment
        self.assertTrue(fulfillment.blocker(drink))
        current = self.client.get(detail).context["pos_version"]
        self.client.post(edit, dict(data, version=current, ingredient=v.pk, amount="0"))
        self.client.post(edit, dict(data, version=current, ingredient=v.pk, condition="99"))
        self.client.post(edit, dict(data, ingredient=v.pk))
        self.assertEqual(drink.recipe.count(), 2)
        self.grant_action("view_cost")
        self.assertContains(self.client.get(detail), "18.4321")

    def test_pos_settings_menu_choices(self):
        self.choose()
        self.grant_action("update")
        detail = self.url("product_detail", self.product)
        edit = self.url("product_edit", self.product)
        page = self.client.get(detail)
        data = dict(operation="pos_settings", workspace_revision=self.form_data()["workspace_revision"],
                    version=page.context["pos_version"], made_to_order="on", menu_editor="1",
                    group_name=["Size", "Size"], group_mode=["one", "one"],
                    choice_name=["Regular", "Large"], choice_price=["0", "-5"])
        self.client.post(edit, data)
        self.product.refresh_from_db()
        self.assertEqual(self.product.menu_groups, [])
        data["choice_price"] = ["0", "15"]
        self.client.post(edit, data)
        self.product.refresh_from_db()
        self.assertEqual(self.product.menu_groups[0]["choices"][1], {"name": "Large", "price": "15.00"})
        self.assertContains(self.client.get(detail), 'value="Large"')

    def test_pos_settings_are_independent_versioned_and_authorized(self):
        self.choose()
        detail = self.url("product_detail", self.product)
        edit = self.url("product_edit", self.product)
        data = self.form_data()
        data = dict(operation="pos_settings", workspace_revision=data["workspace_revision"], featured="on")
        self.assertNotContains(self.client.get(detail), 'id="posMade"')
        self.assertEqual(self.client.post(edit, data).status_code, 403)
        self.grant_action("update")
        page = self.client.get(detail)
        self.assertContains(page, 'id="posMade"')
        data["version"] = page.context["pos_version"]
        self.assertEqual(self.client.post(self.url("product_edit", self.foreign), data).status_code, 404)
        response = self.client.post(edit, dict(data, made_to_order="on"))
        self.assertRedirects(response, detail + "#pos-settings", fetch_redirect_response=False)
        self.product.refresh_from_db()
        self.assertTrue(self.product.featured and self.product.made_to_order)
        self.assertContains(self.client.get(self.url()), "Made to order")
        self.client.post(edit, data)
        self.product.refresh_from_db()
        self.assertTrue(self.product.made_to_order)
        data["version"] = self.client.get(detail).context["pos_version"]
        self.client.post(edit, data)
        self.product.refresh_from_db()
        self.assertFalse(self.product.made_to_order)
        self.assertTrue(self.product.featured)

    def test_pos_settings_block_stock_and_unreserved_carts(self):
        from apps.sales.models import SuspendedSale
        self.choose()
        self.grant_action("update")
        detail = self.url("product_detail", self.product)
        edit = self.url("product_edit", self.product)
        data = dict(operation="pos_settings", workspace_revision=self.client.session[KEY]["revision"],
                    version=self.client.get(detail).context["pos_version"], made_to_order="on")
        variant = self.product.variants.get()
        level = StockLevel.objects.create(warehouse=self.warehouse, variant=variant, quantity=1)
        self.assertContains(self.client.get(detail), "stock balance")
        self.client.post(edit, data)
        self.product.refresh_from_db()
        self.assertFalse(self.product.made_to_order)
        level.quantity = 0
        level.save()
        self.client.post(edit, data)
        self.product.refresh_from_db()
        self.assertTrue(self.product.made_to_order)
        SuspendedSale.objects.create(store=self.branch, warehouse=self.warehouse,
                                     cart=[{"variant_id": variant.pk, "quantity": "1"}])
        response = self.client.get(detail)
        self.assertContains(response, "held sale")
        data.update(version=response.context["pos_version"], featured="on")
        self.client.post(edit, data)
        self.product.refresh_from_db()
        self.assertTrue(self.product.featured and self.product.made_to_order)
        data.pop("made_to_order")
        data["version"] = self.client.get(detail).context["pos_version"]
        self.client.post(edit, data)
        self.product.refresh_from_db()
        self.assertTrue(self.product.made_to_order)

    def test_touch_product_photo_and_creation_mode(self):
        from tempfile import TemporaryDirectory
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.choose()
        self.grant_action("create")
        self.grant_action("update")
        create = self.url("product_create")
        with TemporaryDirectory() as root, self.settings(MEDIA_ROOT=root):
            self.assertContains(self.client.get(create), "multipart/form-data")
            photo = BytesIO()
            Image.new("RGB", (16, 16)).save(photo, "PNG")
            data = self.form_data(image=SimpleUploadedFile("latte.png", photo.getvalue(), "image/png"),
                                  made_to_order="on", featured="on")
            response = self.client.post(create, data)
            self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context["form"].errors)
            product = Product.objects.get(name=data["name"])
            self.assertTrue(product.made_to_order and product.featured and product.image)
            self.assertTrue(product.image.name.endswith(".webp"))
            edit = self.url("product_edit", product)
            self.assertContains(self.client.get(edit), 'name="image-clear"')
            self.assertEqual(self.client.post(edit, self.form_data(**{"image-clear": "on"})).status_code, 302)
            product.refresh_from_db()
            self.assertFalse(product.image)
            self.assertTrue(product.made_to_order)

    def test_marketing_video_upload_authorization_validation_and_cleanup(self):
        from tempfile import TemporaryDirectory
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.catalog import marketing_video
        from apps.catalog.tests.video_fixtures import VIDEO_MP4

        def upload(name="demo.mp4", body=VIDEO_MP4):
            return SimpleUploadedFile(name, body, "video/mp4")

        self.choose()
        detail = self.url("product_detail", self.product)
        edit = self.url("product_edit", self.product)
        video = detail + "?video=1"
        data = dict(operation="marketing_video", workspace_revision=self.client.session[KEY]["revision"],
                    version=self.client.get(detail).context["pos_version"])
        with TemporaryDirectory() as root, self.settings(PRIVATE_PRODUCT_VIDEO_ROOT=root):
            self.assertNotContains(self.client.get(detail), "product-video-upload")
            self.assertEqual(self.client.post(edit, dict(data, video=upload())).status_code, 403)
            self.assertEqual(self.client.get(video).status_code, 404)
            self.grant_action("update")
            self.assertContains(self.client.get(detail), "product-video-upload")
            for bad in (upload("demo.html"), upload(body=b"<html>fake video</html>"),
                        upload(body=b"")):
                self.assertEqual(self.client.post(edit, dict(data, video=bad)).status_code, 302)
                self.product.refresh_from_db()
                self.assertFalse(self.product.marketing_video_key)
            from unittest.mock import patch
            with patch.object(marketing_video, "MAX_BYTES", 1):
                self.assertEqual(self.client.post(edit, dict(data, video=upload())).status_code, 302)
                self.product.refresh_from_db()
                self.assertFalse(self.product.marketing_video_key)
            self.assertEqual(self.client.post(edit, dict(data, video=upload(), remove="yes")).status_code, 302)
            self.assertEqual(self.client.post(self.url("product_edit", self.foreign),
                                              dict(data, video=upload())).status_code, 404)
            self.assertEqual(self.client.post(edit, dict(data, video=upload())).status_code, 302)
            self.product.refresh_from_db()
            first = self.product.marketing_video_key
            self.assertRegex(first, r"^[0-9a-f]{32}\.mp4$")
            self.assertTrue(marketing_video.storage().exists(first))
            self.assertContains(self.client.get(detail), "Video attached")
            self.assertNotContains(self.client.get(detail), first)
            self.assertEqual(self.client.get(self.url("product_detail", self.foreign) + "?video=1").status_code, 404)
            response = self.client.get(video, HTTP_RANGE="bytes=0-31")
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response["Content-Type"], "video/mp4")
            self.assertEqual(b"".join(response.streaming_content), VIDEO_MP4[:32])
            self.assertEqual(self.client.post(edit, dict(data, video=upload())).status_code, 403)
            data["version"] = self.client.get(detail).context["pos_version"]
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.post(edit, dict(data, video=upload())).status_code, 302)
            self.product.refresh_from_db()
            second = self.product.marketing_video_key
            self.assertNotEqual(first, second)
            self.assertFalse(marketing_video.storage().exists(first))
            self.assertTrue(marketing_video.storage().exists(second))
            data["version"] = self.client.get(detail).context["pos_version"]
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.post(edit, dict(data, remove="yes")).status_code, 302)
            self.product.refresh_from_db()
            self.assertFalse(self.product.marketing_video_key)
            self.assertFalse(marketing_video.storage().exists(second))
            self.assertEqual(self.client.get(video).status_code, 404)

    def test_marketing_video_cleanup_waits_for_last_product_deletion(self):
        from tempfile import TemporaryDirectory
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.catalog import marketing_video
        from apps.catalog.tests.video_fixtures import VIDEO_MP4

        with TemporaryDirectory() as root, self.settings(PRIVATE_PRODUCT_VIDEO_ROOT=root):
            key = marketing_video.save_upload(SimpleUploadedFile("demo.mp4", VIDEO_MP4))
            items = [Product.objects.create(
                business_entity=self.business, name=f"Video sample {i}", category=self.category,
                base_unit=self.unit, marketing_video_key=key,
            ) for i in range(2)]
            for index, item in enumerate(items):
                with self.captureOnCommitCallbacks(execute=True):
                    item.delete()
                    self.assertTrue(marketing_video.storage().exists(key))
                self.assertEqual(marketing_video.storage().exists(key), index == 0)

    @override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True)
    def test_sole_assignment_auto_selects_and_clearing_blocks_catalog(self):
        self.client.force_login(self.staff)
        response = self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session[KEY]["branch_id"], self.branch.pk)
        self.assertContains(self.client.get(self.url()), self.product.name)
        self.assertEqual(self.client.post(reverse("stores:workspace_switch"), {"branch": ""}).status_code, 302)
        self.assertIsNone(self.client.session[KEY]["branch_id"])
        self.assertEqual(self.client.get(self.url()).status_code, 403)
        self.assertEqual(self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk}).status_code, 302)
        response = self.client.get(self.url())
        self.assertContains(response, self.product.name)
        self.assertNotContains(response, self.foreign.name)
        self.assertEqual(self.client.post(reverse("stores:workspace_switch"), {"branch": ""}).status_code, 302)
        self.assertEqual(self.client.session[KEY]["business_id"], self.business.pk)
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def test_individual_denials_hide_writes_and_reject_direct_requests(self):
        self.grant_action("create")
        self.grant_action("update")
        self.choose()
        create = self.url("product_create")
        edit = self.url("product_edit", self.product)
        override = PersonnelCapabilityOverride.objects.create(
            membership=self.member, capability=self.capabilities["create"], decision="deny",
        )
        listing = self.client.get(self.url())
        self.assertNotContains(listing, create)
        self.assertContains(listing, edit)
        self.assertEqual(self.client.get(create).status_code, 403)
        self.assertEqual(self.client.post(create, self.form_data()).status_code, 403)
        override.delete()
        PersonnelCapabilityOverride.objects.create(
            membership=self.member, capability=self.capabilities["update"], decision="deny",
        )
        listing = self.client.get(self.url())
        self.assertContains(listing, create)
        self.assertNotContains(listing, edit)
        self.assertFalse(self.client.get(self.url("product_detail", self.product)).context["can_product_edit"])
        self.assertEqual(self.client.get(edit).status_code, 403)
        self.assertEqual(self.client.post(edit, self.form_data()).status_code, 403)

    def test_missing_detail_route_hides_both_view_links(self):
        self.choose()
        PageRoute.objects.filter(route_name="catalog:product_detail").delete()
        detail = self.url("product_detail", self.product)
        response = self.client.get(self.url())
        self.assertContains(response, self.product.name)
        self.assertNotContains(response, detail)
        self.assertEqual(self.client.get(detail).status_code, 403)

    def test_unavailable_detail_returns_editor_to_list(self):
        self.grant_action("update")
        self.choose()
        PageRoute.objects.filter(route_name="catalog:product_detail").delete()
        edit = self.url("product_edit", self.product)
        self.assertEqual(self.client.get(edit).context["back_url"], self.url())
        response = self.client.post(edit, self.form_data(name="Updated without detail"))
        self.assertRedirects(response, self.url(), fetch_redirect_response=False)
        self.product.refresh_from_db()
        self.assertEqual(self.product.name, "Updated without detail")

    def test_list_route_revocation_closes_open_product_forms(self):
        self.grant_action("create")
        self.grant_action("update")
        self.choose()
        edit = self.url("product_edit", self.product)
        self.assertEqual(self.client.get(edit).status_code, 200)
        PageRoute.objects.filter(route_name="catalog:product_list").delete()
        self.assertEqual(self.client.get(self.url("product_detail", self.product)).status_code, 403)
        for route in (edit, self.url("product_create")):
            self.assertEqual(self.client.post(route, self.form_data()).status_code, 403)
        self.assertFalse(Product.objects.filter(name="Catalog pilot created").exists())

    def test_pos_product_filters_combine_and_retain_multi_selection(self):
        self.choose()
        first = Category.objects.create(business_entity=self.business, name="Coffee", code="CF")
        second = Category.objects.create(business_entity=self.business, name="Tea", code="TE")
        Product.objects.filter(pk=self.product.pk).update(category=first, featured=True, made_to_order=True)
        params = {"category": [first.pk, second.pk], "featured": "yes", "made_to_order": "yes"}
        page = self.client.get(self.url(), params)
        self.assertContains(page, self.product.name)
        self.assertContains(page, "data-filter-picker=", count=3)
        self.assertEqual(page.context["querystring"].count("category="), 2)
        self.assertNotContains(page, self.foreign.name)
        for key in ("featured", "made_to_order"):
            self.assertNotContains(self.client.get(self.url(), dict(params, **{key: "no"})), self.product.name)
        invalid = self.client.get(self.url(), {"min_price": "30", "max_price": "10"})
        self.assertContains(invalid, "Maximum price must be at least")

    def test_filters_apply_to_default_variant_and_business_only(self):
        self.choose()
        own = Category.objects.create(business_entity=self.business, name="Local grains", code="LC")
        other = Category.objects.create(business_entity=self.other, name="Private grains", code="LC")
        Product.objects.filter(pk=self.product.pk).update(category=own, track_expiry=True)
        url = self.url()
        page = self.client.get(url, {"category": own.pk, "expiry_tracking": "tracked", "max_price": "25"})
        self.assertContains(page, self.product.name)
        self.assertNotContains(page, other.name)
        for filters in ({"category": other.pk}, {"expiry_tracking": "not_tracked"}, {"min_price": "26"}):
            self.assertNotContains(self.client.get(url, filters), self.product.name)

    @override_settings(ERP_CATALOG_CONFIG_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True)
    def test_variant_creation_needs_its_own_grant(self):
        self.client.force_login(self.staff)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})
        PageRoute.objects.update_or_create(route_name="catalog:variant_create", slug="",
                                           defaults={"page": self.catalog_page})
        url = self.url("variant_create", self.product)
        self.assertEqual(self.client.get(url).status_code, 403)
        resource, _ = ModuleResource.objects.get_or_create(
            module_id=CATALOG, code="variants", defaults={"name": "Variants"})
        cap, _ = ResourceCapability.objects.update_or_create(
            resource=resource, action=self.capabilities["create"].action, defaults={"is_active": True})
        JobPositionCapability.objects.create(position=self.position, capability=cap)
        self.assertContains(self.client.get(self.url("product_detail", self.product)), "Add variant")
        response = self.client.get(url)
        self.assertContains(response, "Save variant")
        self.assertContains(response, 'data-active-tab="attributes"')
        html = response.content.decode()
        required, optional = html.split('id="catalog-optional-heading"', 1)
        for field in response.context["form"].visible_fields():
            marker = f'data-catalog-field="{field.name}"'
            self.assertEqual(html.count(marker), 1)
            self.assertIn(marker, required if field.field.required else optional)
        self.assertNotContains(response, 'name="cost_price"')
        self.assertContains(response, 'id="catalog-panel-attributes"')
        self.assertEqual(self.client.get(self.url("variant_create", self.foreign)).status_code, 404)
        data = dict(workspace_revision=self.client.session[KEY]["revision"], sku="blue-1",
                    name="Blue", selling_price="18", wholesale_price="15")
        self.assertEqual(self.client.post(url, dict(data, cost_price="10")).status_code, 403)
        invalid = self.client.post(url, dict(data, size="S", color="Blue", scale_prefix="20"))
        self.assertContains(invalid, 'data-active-tab="selling"')
        self.assertContains(invalid, 'href="#id_measure_mode"')
        self.assertContains(invalid, 'value="S"')
        self.assertRedirects(self.client.post(url, dict(data, size="S", color="Blue")),
                             self.url("product_detail", self.product) + "#variants", fetch_redirect_response=False)
        saved = self.product.variants.get(sku="BLUE-1")
        self.assertFalse(saved.is_default)
        self.assertEqual((saved.size, saved.color), ("S", "Blue"))
        self.assertEqual(self.client.post(url, data).status_code, 200)

    @override_settings(ERP_CATALOG_CONFIG_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True)
    def test_station_requires_grant_and_uses_branch(self):
        v = self.variant_workspace()
        self.warehouse.is_default = True
        self.warehouse.save()
        unit = v.product.base_unit
        unit.abbreviation, unit.allow_decimal = "kg", True
        unit.save()
        v.measure_mode = "weight"
        v.save()
        level = StockLevel.objects.create(warehouse=self.warehouse, variant=v, quantity=50)
        call_command("prepare_weighing_station", "--apply", stdout=StringIO())
        call_command("prepare_weighing_station", "--apply", stdout=StringIO())
        url = reverse("catalog:weighing")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.variant_grant("weighing", "print")
        self.assertContains(self.client.get(self.url()), "Weighing Station")
        self.assertContains(self.client.get(url), v.sku)
        self.assertEqual(self.client.get(url, {"item": self.foreign.default_variant.pk}).status_code, 404)
        selected = f"{url}?item={v.pk}"
        self.assertContains(self.client.get(selected), "Gross")
        data = dict(workspace_revision=self.client.session[KEY]["revision"], level=level.pk,
                    gross="2.350", tare="50", rate="20.00")
        result = self.client.post(selected, data, follow=True)
        self.assertContains(result, "<svg")
        shelf = self.client.post(selected + "&mode=shelf", dict(data, count="3", cost="1.25"), follow=True)
        self.assertEqual(len(shelf.context["labels"]), 3)
        code = shelf.context["labels"][0].code
        monitor = self.client.get(url, {"mode": "monitor", "find": code, "status": "shelf"})
        self.assertContains(monitor, "On shelf")
        self.assertEqual(monitor.context["discrepancies"], [])
        self.assertEqual(monitor.context["closing_count"], 1)
        self.assertEqual(monitor.context["valid_shelf"], 3)
        StockLevel.objects.filter(pk=level.pk).update(packed=10)
        check = self.client.get(url, {"mode": "monitor", "status": "closing"})
        self.assertContains(check, "Packed balances differ")
        self.assertEqual(check.context["history"].paginator.count, 1)
        StockLevel.objects.filter(pk=level.pk).update(packed=Decimal("9.200"))
        self.assertEqual(monitor.context["history"].paginator.count, 1)
        close = dict(workspace_revision=data["workspace_revision"], code=code, action="damaged", reason="Torn")
        self.assertEqual(self.client.post(url, close).status_code, 403)
        self.assertEqual(self.client.post(url, dict(close, action="unpacked")).status_code, 302)
        level.refresh_from_db()
        self.assertEqual(level.packed, Decimal("6.900"))
        self.assertEqual(result.context["ticket"].kg, Decimal("2.300"))
        self.assertEqual(self.client.post(selected, dict(data, workspace_revision="old")).status_code, 403)

    def variant_workspace(self):
        from .catalog_config import VARIANT_ROUTES
        self.client.force_login(self.staff)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})
        for name in VARIANT_ROUTES:
            PageRoute.objects.update_or_create(route_name="catalog:" + name, slug="",
                                               defaults={"page": self.catalog_page})
        return ProductVariant.objects.create(product=self.product, name="Blue", sku="BLUE-1",
                                             selling_price=20, cost_price=9, wholesale_price=15)

    def variant_grant(self, resource, action):
        group, _ = ModuleResource.objects.get_or_create(
            module_id=CATALOG, code=resource, defaults={"name": resource})
        verb, _ = CapabilityAction.objects.get_or_create(code=action, defaults={"name": action})
        cap, _ = ResourceCapability.objects.update_or_create(
            resource=group, action=verb, defaults={"is_active": True})
        return JobPositionCapability.objects.create(position=self.position, capability=cap)

    def variant_tokens(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return dict(workspace_revision=self.client.session[KEY]["revision"], version=response.context["version"])

    @override_settings(ERP_CATALOG_CONFIG_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True)
    def test_edit_variant_is_scoped_and_preserves_cost(self):
        v = self.variant_workspace()
        url = self.url("variant_edit", v)
        self.assertEqual(self.client.get(url).status_code, 403)
        grant = self.variant_grant("variants", "update")
        self.assertEqual(self.client.get(self.url("variant_edit", self.foreign.default_variant)).status_code, 404)
        self.assertEqual(self.client.get(self.url("variant_edit", self.product.default_variant)).status_code, 403)
        data = dict(self.variant_tokens(url), name="Ocean blue", size="M", color="Blue", sku=v.sku, selling_price="25", wholesale_price="19")
        self.assertEqual(self.client.post(url, dict(data, cost_price="5")).status_code, 403)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(self.client.post(url, data).status_code, 403)
        v.refresh_from_db()
        self.assertEqual((v.name, v.selling_price, v.cost_price), ("Ocean blue", 25, 9))
        self.assertEqual((v.size, v.color), ("M", "Blue"))
        grant.delete()
        self.assertEqual(self.client.get(url).status_code, 403)

    @override_settings(ERP_CATALOG_CONFIG_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True)
    def test_variant_image_uses_reviewed_upload_validation(self):
        from io import BytesIO
        from tempfile import TemporaryDirectory
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        v = self.variant_workspace()
        self.variant_grant("variants", "update")
        url = self.url("variant_edit", v)
        with TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            data = dict(self.variant_tokens(url), name=v.name, size="36", color="Blue", sku=v.sku,
                        selling_price="25", wholesale_price="19")
            invalid = SimpleUploadedFile("bad.jpg", b"not a photograph", content_type="image/jpeg")
            self.assertEqual(self.client.post(url, dict(data, image=invalid)).status_code, 200)
            v.refresh_from_db()
            self.assertFalse(v.image)
            buffer = BytesIO()
            Image.new("RGB", (30, 30), "blue").save(buffer, "PNG")
            image = SimpleUploadedFile("blue.png", buffer.getvalue(), content_type="image/png")
            self.assertEqual(self.client.post(url, dict(data, image=image)).status_code, 302)
            v.refresh_from_db()
            self.assertTrue(v.image.name.endswith(".webp"))
            self.assertEqual((v.size, v.color), ("36", "Blue"))
            self.assertTrue(v.image.storage.exists(v.image.name))

    @override_settings(ERP_CATALOG_CONFIG_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True)
    def test_variant_status_requires_direction_and_clear_stock(self):
        v = self.variant_workspace()
        detail = self.url("product_detail", self.product)
        url = self.url("variant_toggle", v)

        def tokens(row, action):
            result = self.client.get(detail)
            current = next(item for item in result.context["variants"] if item.pk == row.pk)
            return dict(workspace_revision=self.client.session[KEY]["revision"],
                        version=current.token, target_status=action)

        self.variant_grant("variants", "deactivate")
        default = self.product.default_variant
        self.assertEqual(self.client.post(self.url("variant_toggle", default), tokens(default, "deactivate")).status_code, 403)
        level = StockLevel.objects.create(warehouse=self.warehouse, variant=v, quantity=2)
        data = tokens(v, "deactivate")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        v.refresh_from_db()
        self.assertTrue(v.is_active)
        StockLevel.objects.filter(pk=level.pk).update(quantity=0)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        v.refresh_from_db()
        self.assertFalse(v.is_active)
        data = tokens(v, "activate")
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.variant_grant("variants", "activate")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        v.refresh_from_db()
        self.assertTrue(v.is_active)

    @override_settings(ERP_CATALOG_CONFIG_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True)
    def test_barcodes_and_labels_have_separate_grants(self):
        from apps.catalog.ean import is_valid_ean13
        from apps.catalog.models import ProductBarcode
        v = self.variant_workspace()
        add = self.url("barcode_create", v)
        label = self.url("variant_label", v)
        self.assertEqual(self.client.get(add).status_code, 403)
        self.variant_grant("barcodes", "create")
        self.assertEqual(self.client.get(self.url("barcode_create", self.foreign.default_variant)).status_code, 404)
        data = self.variant_tokens(add)
        self.assertEqual(self.client.post(add, dict(data, code=v.sku)).status_code, 200)
        self.assertRedirects(self.client.post(add, dict(data, generate="on")),
                             self.url("product_detail", self.product) + "#variants", fetch_redirect_response=False)
        first = v.barcodes.get()
        self.assertTrue(first.is_primary and is_valid_ean13(first.code))
        self.assertEqual(self.client.post(add, dict(data, code=first.code)).status_code, 200)
        self.assertEqual(self.client.post(add, dict(data, code="SECOND")).status_code, 302)
        self.assertEqual(self.client.get(label).status_code, 403)
        self.variant_grant("labels", "print")
        response = self.client.get(label, {"copies": 70})
        self.assertEqual(response.context["copy_count"], 60)
        self.assertContains(response, "<svg")
        self.assertEqual(self.client.get(self.url("variant_label", self.foreign.default_variant)).status_code, 404)
        delete = self.url("barcode_delete", first)
        detail = self.client.get(self.url("product_detail", self.product))
        row = next(item for item in detail.context["variants"] if item.pk == v.pk)
        data["version"] = next(b.token for b in row.barcodes.all() if b.pk == first.pk)
        self.assertEqual(self.client.post(delete, data).status_code, 403)
        self.variant_grant("barcodes", "delete")
        foreign = ProductBarcode.objects.create(variant=self.foreign.default_variant, code=first.code)
        self.assertEqual(self.client.post(self.url("barcode_delete", foreign), data).status_code, 404)
        self.assertEqual(self.client.post(delete, data).status_code, 302)
        self.assertEqual(v.barcodes.get(is_primary=True).code, "SECOND")
        self.assertTrue(ProductBarcode.objects.filter(pk=foreign.pk).exists())

    def tools_workspace(self):
        from .catalog_config import PRODUCT_TOOLS
        self.client.force_login(self.staff)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})
        for name in PRODUCT_TOOLS:
            PageRoute.objects.update_or_create(route_name="catalog:" + name, slug="",
                                               defaults={"page": self.catalog_page})
        self.local_category = Category.objects.create(
            business_entity=self.business, name="Fresh", code="FR", require_expiry=True)
        self.piece = UnitOfMeasurement.objects.create(
            business_entity=self.business, name="Piece", abbreviation="pc")
        return dict(workspace_revision=self.client.session[KEY]["revision"])

    @override_settings(ERP_CATALOG_CONFIG_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True)
    def test_csv_preview_confirm_and_replay(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        tokens = self.tools_workspace()
        url = self.url("product_import")
        grant = self.variant_grant("products", "import")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.grant_action("create")
        self.assertContains(self.client.get(self.url()), "Import products")
        other = Category.objects.create(business_entity=self.other, name="Hidden", code="FR")
        self.assertEqual(self.client.get(self.url("product_import_template")).status_code, 403)
        self.variant_grant("products", "download_template")
        self.assertContains(self.client.get(self.url("product_import_template")), "base_unit")

        def preview(text):
            content = "sku,name,category,base_unit,selling_price,cost_price\n" + text
            return self.client.post(url, dict(tokens, file=SimpleUploadedFile("demo.csv", content.encode())))

        good = "F001,Melon,Fresh,pc,45,\n"
        self.assertContains(preview(good + f"F002,Fruit,{other.name},pc,12,"), "Nothing saved")
        self.assertContains(preview(good + good), "Nothing saved")
        self.assertContains(preview("F003,Rice,Fresh,pc,60,12"), "Cost entry requires")
        response = preview(good)
        self.assertContains(response, "Review 1 new products")
        self.assertFalse(Product.objects.filter(name="Melon").exists())
        data = dict(tokens, preview=response.context["preview"])
        self.assertEqual(self.client.post(url, dict(data, preview="bad")).status_code, 403)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        product = Product.objects.get(business_entity=self.business, name="Melon")
        self.assertEqual(product.default_variant.sku, "F001")
        self.assertTrue(product.track_batches and product.track_expiry)
        self.assertContains(self.client.post(url, data), "Nothing saved")
        grant.delete()
        self.assertEqual(self.client.post(url, data).status_code, 403)

    @override_settings(ERP_CATALOG_CONFIG_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True)
    def test_excel_preview_and_template(self):
        from io import BytesIO
        from openpyxl import load_workbook
        from django.core.files.uploadedfile import SimpleUploadedFile
        tokens = self.tools_workspace()
        self.grant_action("create")
        for code in ("import", "download_template"):
            self.variant_grant("products", code)
        response = self.client.get(self.url("product_import_template"), {"format": "xlsx"})
        book = load_workbook(BytesIO(response.content))
        book.active.append(["FR001", "", "Pear", "", "Fresh", "", "", "pc", "", "", "vat", "", 15])
        out = BytesIO()
        book.save(out)
        url = self.url("product_import")
        response = self.client.post(url, dict(tokens, file=SimpleUploadedFile("fruit.xlsx", out.getvalue())))
        self.assertContains(response, "Review 1 new products")
        self.assertEqual(self.client.post(url, dict(tokens, preview=response.context["preview"])).status_code, 302)
        self.assertEqual(ProductVariant.objects.get(sku="FR001").selling_price, 15)

    @override_settings(ERP_CATALOG_CONFIG_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True)
    def test_filtered_download_and_cost_grants(self):
        self.tools_workspace()
        url = self.url("product_export")
        pdf = self.url("product_export_pdf")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.variant_grant("products", "export")
        self.assertContains(self.client.get(self.url()), "CSV")
        response = self.client.get(url)
        self.assertContains(response, self.product.name)
        self.assertNotContains(response, self.foreign.name)
        self.assertNotContains(response, "Cost")
        self.assertNotContains(self.client.get(url, {"q": "absent"}), self.product.name)
        self.assertEqual(self.client.get(url, {"product_ids": self.foreign.pk}).status_code, 403)
        self.assertEqual(self.client.get(pdf).status_code, 403)
        self.variant_grant("products", "print")
        self.assertTrue(self.client.get(pdf).content.startswith(b"%PDF"))
        self.grant_action("view_cost")
        self.assertContains(self.client.get(url, {"product_ids": self.product.pk}), "18.4321")
        self.assertTrue(self.client.get(url, {"format": "xlsx"}).content.startswith(b"PK"))

    @override_settings(ERP_CATALOG_CONFIG_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True)
    def test_bulk_lifecycle_is_atomic(self):
        data = dict(self.tools_workspace(), product_ids=[self.product.pk], operation="deactivate")
        url = self.url("product_bulk_status")
        self.grant_action("deactivate")
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.variant_grant("products", "bulk_deactivate")
        self.assertEqual(self.client.post(url, dict(data, product_ids=[self.foreign.pk])).status_code, 403)
        other = Product.objects.create(name="Stocked", business_entity=self.business,
                                       category=self.local_category, base_unit=self.piece)
        variant = ProductVariant.objects.create(product=other, sku="STOCKED", selling_price=20, is_default=True)
        StockLevel.objects.create(warehouse=self.warehouse, variant=variant, quantity=1)
        self.assertEqual(self.client.post(url, dict(data, product_ids=[self.product.pk, other.pk])).status_code, 302)
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_active)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.product.refresh_from_db()
        self.assertFalse(self.product.is_active)
        data["operation"] = "activate"
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.grant_action("activate")
        self.variant_grant("products", "bulk_activate")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertTrue(self.product.default_variant.is_active)

    @override_settings(ERP_CATALOG_CONFIG_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True)
    def test_product_conversion_requires_separate_rights(self):
        tokens = self.tools_workspace()
        product = Product.objects.create(name="Test", business_entity=self.business,
                                         category=self.local_category, base_unit=self.piece)
        box = UnitOfMeasurement.objects.create(name="Carton", abbreviation="ctn", business_entity=self.business)
        foreign = UnitOfMeasurement.objects.create(name="Carton", abbreviation="ctn", business_entity=self.other)
        url = self.url("product_conversion_create", product)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.variant_grant("product_conversions", "create")
        data = dict(tokens, from_unit=box.pk, to_unit=self.piece.pk, factor="12")
        self.assertEqual(self.client.post(url, dict(data, from_unit=foreign.pk)).status_code, 200)
        self.assertRedirects(self.client.post(url, data), self.url("product_detail", product) + "#unit-conversions",
                             fetch_redirect_response=False)
        self.assertEqual(self.client.post(url, data).status_code, 200)
        detail = self.client.get(self.url("product_detail", product))
        rule = detail.context["conversions"][0]
        remove = dict(tokens, operation="delete", rule=rule.pk, version=rule.token)
        self.assertEqual(self.client.post(url, remove).status_code, 403)
        self.variant_grant("product_conversions", "delete")
        self.assertEqual(self.client.post(url, remove).status_code, 302)
        self.assertFalse(product.unit_conversions.exists())

    @override_settings(ERP_CATALOG_CONFIG_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=True,
                       ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=True)
    def test_product_stock_requires_inventory_and_selected_branch(self):
        from apps.stores.models import Store, Warehouse
        self.tools_workspace()
        PageRoute.objects.update_or_create(route_name="inventory:overview", slug="", defaults={"page": self.page})
        out = self.client.get(self.url(), {"stock": "out"})
        self.assertIn("stock", out.context["product_filters"].fields)
        self.assertContains(out, self.product.name)
        Product.objects.filter(pk=self.product.pk).update(made_to_order=True)
        self.assertNotContains(self.client.get(self.url(), {"stock": "out"}), self.product.name)
        Product.objects.filter(pk=self.product.pk).update(made_to_order=False)
        store = Store.objects.create(name="Far branch", code="FAR", business_entity=self.business)
        other = Warehouse.objects.create(store=store, code="FARLOC", name="Far location")
        variant = self.product.default_variant
        StockLevel.objects.create(warehouse=self.warehouse, variant=variant, quantity=7)
        StockLevel.objects.create(warehouse=other, variant=variant, quantity=80)
        url = self.url("product_detail", self.product)
        response = self.client.get(url)
        self.assertEqual([s.quantity for s in response.context["stock_rows"]], [7])
        self.assertContains(response, 'aria-controls="stock-by-location"')
        self.assertContains(response, 'id="stock-by-location" data-product-pane')
        self.page_grant.delete()
        response = self.client.get(url)
        self.assertFalse(response.context["can_inventory"])
        self.assertNotContains(response, 'aria-controls="stock-by-location"')
        self.assertNotContains(response, 'id="stock-by-location" data-product-pane')

    def test_product_list_thumbnail_uses_default_variant_as_fallback(self):
        self.choose()
        self.assertContains(self.client.get(self.url()), "table-product-image-placeholder")
        variant = self.product.variants.get()
        variant.image = "variants/coffee.jpg"
        variant.save(update_fields=["image"])
        self.assertContains(self.client.get(self.url()), f'src="{variant.image.url}"')
        self.product.image = "products/latte.jpg"
        self.product.save(update_fields=["image"])
        response = self.client.get(self.url())
        self.assertContains(response, f'src="{self.product.image.url}"')
        self.assertContains(response, f'data-fallback-src="{variant.image.url}"')
        self.assertContains(response, "product-thumbnails.js")

    def test_view_only_scope_and_buttons(self):
        self.choose()
        response = self.client.get(self.url())
        self.assertContains(response, self.product.name)
        self.assertNotContains(response, self.foreign.name)
        self.assertIsNone(response.context["create_url"])
        self.assertNotIn("Cost", [col.label for col in response.context["columns"]])
        self.assertNotContains(response, self.url("product_edit", self.product))
        self.assertIn("no-store", response["Cache-Control"])
        detail = self.client.get(self.url("product_detail", self.product))
        self.assertFalse(detail.context["can_cost"])
        self.assertFalse(detail.context["can_inventory"])
        self.assertFalse(detail.context["can_product_edit"])

    def test_repeated_sku_and_barcode_resolve_in_their_own_business(self):
        from apps.catalog.models import ProductBarcode
        from apps.catalog.services import find_variant_by_code
        for product in (self.product, self.foreign):
            ProductBarcode.objects.create(variant=product.variants.get(), code="SHARED-123")
        for product in (self.product, self.foreign):
            for code in ("CAT-PILOT-001", "SHARED-123"):
                match = find_variant_by_code(code, business_entity=product.business_entity)
                self.assertEqual(match.product_id, product.pk)

    def test_foreign_unit_blocks_catalog_and_purchase_choices(self):
        from apps.purchases.scope import PurchaseScope
        self.choose(self.owner)
        unit = UnitOfMeasurement.objects.create(business_entity=self.other, name="Foreign case", abbreviation="frc")
        Product.objects.filter(pk=self.product.pk).update(purchase_unit=unit)
        self.assertNotContains(self.client.get(self.url()), self.product.name)
        self.assertEqual(self.client.get(self.url("product_detail", self.product)).status_code, 404)
        scope = PurchaseScope(self.owner, branch=self.branch)
        self.assertFalse(scope.variants.filter(product=self.product).exists())

    def test_cross_tenant_detail_and_edit(self):
        self.choose(self.owner)
        for debug in (False, True):
            with self.settings(DEBUG=debug):
                response = self.client.get(self.url("product_detail", self.foreign))
                self.assertContains(response, "Back to products", status_code=404)
                self.assertNotContains(response, self.foreign.name, status_code=404)
                self.assertNotContains(response, "URLconf", status_code=404)
        self.assertEqual(self.client.post(
            self.url("product_edit", self.foreign), self.form_data(),
        ).status_code, 404)
        self.assertEqual(self.foreign.default_variant.selling_price, Decimal("25"))

    def test_requires_explicit_workspace_and_no_query_override(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url()).status_code, 403)
        self.choose(self.owner)
        self.assertEqual(self.client.get(self.url(), {"business_id": self.other.pk}).status_code, 403)

    def test_personnel_requires_create_capability(self):
        self.choose()
        response = self.client.post(self.url("product_create"), self.form_data())
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Product.objects.filter(name="Catalog pilot created").exists())
        self.grant_action("create")
        response = self.client.post(self.url("product_create"), self.form_data())
        self.assertEqual(response.status_code, 302)
        saved = Product.objects.get(name="Catalog pilot created")
        self.assertEqual(saved.business_entity_id, self.business.pk)
        self.assertEqual(saved.default_variant.sku, "CAT-NEW-001")
        self.assertEqual(saved.default_variant.selling_price, Decimal("65"))

    def test_owner_create_and_edit_with_cost(self):
        self.choose(self.owner)
        page = self.client.get(self.url("product_create"))
        html = page.content.decode()
        required, optional = html.split('id="catalog-optional-heading"', 1)
        for field in page.context["form"].visible_fields():
            marker = f'data-catalog-field="{field.name}"'
            self.assertEqual(html.count(marker), 1)
            self.assertIn(marker, required if field.field.required else optional)
        self.assertContains(page, "Save this product first to attach a marketing video.")
        invalid = self.client.post(self.url("product_create"), self.form_data(wholesale_price="-1"))
        self.assertContains(invalid, 'data-active-tab="pricing"')
        self.assertContains(invalid, 'href="#id_wholesale_price"')
        response = self.client.post(self.url("product_create"), self.form_data(cost_price="12.50"))
        self.assertEqual(response.status_code, 302)
        saved = Product.objects.get(name="Catalog pilot created")
        self.assertEqual(saved.default_variant.cost_price, Decimal("12.50"))
        data = self.form_data(name="Updated catalog product", cost_price="13", selling_price="70")
        response = self.client.post(self.url("product_edit", saved), data)
        self.assertEqual(response.status_code, 302)
        saved.refresh_from_db()
        self.assertEqual(saved.name, "Updated catalog product")
        self.assertEqual(saved.default_variant.cost_price, Decimal("13"))

    def test_update_without_cost_cannot_change_cost(self):
        self.grant_action("update")
        self.choose()
        url = self.url("product_edit", self.product)
        response = self.client.get(url)
        self.assertNotIn("cost_price", response.context["form"].fields)
        self.assertEqual(self.client.post(url, self.form_data(cost_price="0")).status_code, 403)
        response = self.client.post(url, self.form_data(name="Updated local", is_active=""))
        self.assertEqual(response.status_code, 302)
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_active)
        self.assertEqual(self.product.default_variant.cost_price, Decimal("18.4321"))

    def test_view_cost_without_update_cost(self):
        self.grant_action("view_cost")
        self.grant_action("update")
        self.choose()
        self.assertTrue(self.client.get(self.url("product_detail", self.product)).context["can_cost"])
        self.assertEqual(self.client.post(
            self.url("product_edit", self.product), self.form_data(cost_price="0"),
        ).status_code, 403)

    def test_stale_form_rejected(self):
        self.choose(self.owner)
        self.assertEqual(self.client.post(
            self.url("product_create"), self.form_data(workspace_revision="stale"),
        ).status_code, 403)
        self.assertFalse(Product.objects.filter(name="Catalog pilot created").exists())

    def test_toggle_requires_correct_action_and_expected_status(self):
        self.choose()
        url = self.url("product_toggle", self.product)
        self.assertEqual(self.client.post(url, self.form_data(target_status="archive")).status_code, 403)
        self.grant_action("deactivate")
        self.assertEqual(self.client.post(url, self.form_data(target_status="archive")).status_code, 302)
        self.product.refresh_from_db()
        self.assertFalse(self.product.is_active)
        self.assertEqual(self.client.post(url, self.form_data(target_status="restore")).status_code, 403)
        self.grant_action("activate")
        self.assertEqual(self.client.post(url, self.form_data(target_status="archive")).status_code, 403)
        self.assertEqual(self.client.post(url, self.form_data(target_status="restore")).status_code, 302)

    def test_stock_blocks_archive(self):
        self.choose(self.owner)
        StockLevel.objects.create(warehouse=self.warehouse, variant=self.product.default_variant, quantity=2)
        response = self.client.post(
            self.url("product_toggle", self.product), self.form_data(target_status="archive"),
        )
        self.assertEqual(response.status_code, 302)
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_active)

    def test_unreviewed_routes_denied_even_to_owner(self):
        self.choose(self.owner)
        for name in ("product_export", "product_import", "product_cleanup", "category_list"):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(self.url(name)).status_code, 403)
        self.assertEqual(self.client.post(self.url("product_bulk_status"), {}).status_code, 403)

    def test_revoked_grant_and_paused_subscription(self):
        self.choose()
        self.catalog_grant.delete()
        self.assertEqual(self.client.get(self.url()).status_code, 403)
        self.choose(self.owner)
        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def test_platform_denied(self):
        self.client.force_login(self.platform)
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def test_unsynchronized_route_denied(self):
        self.choose(self.owner)
        PageRoute.objects.filter(route_name="catalog:product_list").delete()
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def setup_arguments(self):
        for route in BY_KEY["catalog.products"].routes:
            PageRoute.objects.update_or_create(
                route_name=route, slug="", defaults={"page": self.catalog_page},
            )
        return {
            "database_name": str(connection.settings_dict["NAME"]),
            "business_id": self.business.pk, "branch_id": self.branch.pk,
            "activate_reviewed_capabilities": True, "stdout": StringIO(),
        }

    @override_settings(DEBUG=True, APP_ENV="test")
    def test_prepare_activates_only_reviewed_capabilities(self):
        if str(connection.settings_dict.get("HOST") or "").strip().lower() not in {
            "", "localhost", "127.0.0.1", "::1",
        }:
            self.skipTest("Activation is local-only.")
        capability = self.capabilities["create"]
        capability.is_active = False
        capability.save(update_fields=["is_active"])
        options = self.setup_arguments()
        grant_count = JobPositionCapability.objects.count()
        call_command("prepare_catalog_products_pilot", **options)
        capability.refresh_from_db()
        self.assertFalse(capability.is_active)
        call_command("prepare_catalog_products_pilot", apply=True, **options)
        capability.refresh_from_db()
        self.assertTrue(capability.is_active)
        self.assertEqual(JobPositionCapability.objects.count(), grant_count)

    def test_prepare_refuses_retained_grants(self):
        capability = self.capabilities["create"]
        self.grant_action("create")
        capability.is_active = False
        capability.save(update_fields=["is_active"])
        with self.assertRaisesMessage(CommandError, "Review retained capability grants"):
            call_command("prepare_catalog_products_pilot", **self.setup_arguments())
        capability.refresh_from_db()
        self.assertFalse(capability.is_active)

    @override_settings(ERP_CATALOG_PRODUCTS_PILOT_ENABLED=False)
    def test_disabled_flag_keeps_legacy_restricted_boundary(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def catalog_alias(self):
        return reverse("accounts:branch_records", args=["catalog"])

    def assert_catalog_navigation(self, response, *, allowed):
        self.assertEqual(response.status_code, 200)
        hrefs = [link["href"].partition("?")[0] for link in response.context["nav"]
                 if link["type"] == "link"]
        self.assertEqual(hrefs.count(self.url()), int(allowed))
        self.assertNotIn(self.catalog_alias(), hrefs)

    def test_personnel_navigation_uses_shared_products_page_and_action_buttons(self):
        self.grant_action("create")
        self.grant_action("update")
        self.choose()
        response = self.client.get(reverse("accounts:my_permissions"))
        self.assert_catalog_navigation(response, allowed=True)
        self.assertIn({"label": "Products", "href": self.url()},
                      response.context["reviewed_tools"])
        self.assertNotIn("catalog", response.context["reads"])

        response = self.client.get(self.catalog_alias(), {"branch": self.branch.pk})
        self.assertRedirects(response, self.url(), fetch_redirect_response=False)
        response = self.client.get(self.url())
        self.assert_catalog_navigation(response, allowed=True)
        self.assertEqual(response.context["create_url"], self.url("product_create"))
        self.assertContains(response, self.url("product_edit", self.product))
        self.assertNotIn("Cost", [column.label for column in response.context["columns"]])

    def test_workspace_must_be_selected_and_is_not_disguised_as_default_branch(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("accounts:my_permissions"))
        self.assert_catalog_navigation(response, allowed=False)
        self.assertContains(response, "Choose operational branch")
        self.assertTrue(response.context["select_operational_branch"])
        self.assertNotIn(KEY, self.client.session)
        self.assertEqual(self.client.get(self.catalog_alias(), {
            "branch": self.branch.pk,
        }).status_code, 403)
        self.choose()
        response = self.client.get(reverse("accounts:my_permissions"))
        self.assert_catalog_navigation(response, allowed=True)
        self.assertFalse(response.context.get("select_operational_branch", False))
        self.assertEqual(response.context["workspace_indicator"].pk, self.branch.pk)

    def test_revoked_page_removes_both_navigation_and_legacy_read_fallback(self):
        self.choose()
        self.catalog_grant.delete()
        response = self.client.get(reverse("accounts:my_permissions"))
        self.assert_catalog_navigation(response, allowed=False)
        self.assertNotIn("catalog", response.context["reads"])
        self.assertEqual(self.client.get(self.catalog_alias(), {
            "branch": self.branch.pk,
        }).status_code, 403)
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def test_individual_action_allow_and_deny_control_canonical_navigation(self):
        JobPositionCapability.objects.filter(
            position=self.position, capability=self.capabilities["view"],
        ).delete()
        override = PersonnelCapabilityOverride.objects.create(
            membership=self.member, capability=self.capabilities["view"], decision="allow",
        )
        self.choose()
        response = self.client.get(reverse("accounts:my_permissions"))
        self.assert_catalog_navigation(response, allowed=True)
        self.assertIn({"label": "Products", "href": self.url()},
                      response.context["reviewed_tools"])
        override.decision = "deny"
        override.save(update_fields=["decision"])
        response = self.client.get(reverse("accounts:my_permissions"))
        self.assert_catalog_navigation(response, allowed=False)
        self.assertEqual(self.client.get(self.catalog_alias(), {
            "branch": self.branch.pk,
        }).status_code, 403)

    def test_legacy_alias_does_not_accept_other_or_ambiguous_branch(self):
        self.choose()
        for query in ("", f"?branch={self.other_branch.pk}",
                      f"?branch={self.branch.pk}&branch={self.branch.pk}"):
            self.assertEqual(self.client.get(self.catalog_alias() + query).status_code, 403)

    @override_settings(ERP_CATALOG_PRODUCTS_PILOT_ENABLED=False)
    def test_disabled_catalog_flag_preserves_legacy_branch_read(self):
        self.client.force_login(self.staff)
        response = self.client.get(self.catalog_alias(), {"branch": self.branch.pk})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/branch_records.html")

    def test_stocked_replacement_with_sales_history(self):
        from apps.sales.models import Sale, SaleItem
        from apps.catalog.product_deletion import check_product_deletion
        self.choose(self.owner)
        self.product.made_to_order = self.product.featured = True
        self.product.save()
        original = self.product.default_variant
        other = ProductVariant.objects.create(product=self.product, name="Large",
                                              sku="LARGE-CPLT", size="L", selling_price=30)
        sale = Sale.objects.create(store=self.branch, warehouse=self.warehouse, subtotal=25, total=25)
        line = SaleItem.objects.create(sale=sale, variant=original, product_name=self.product.name,
                                       sku=original.sku, quantity=1, unit="cpu", unit_price=25,
                                       gross_amount=25, net_amount=25, line_total=25)
        url = self.url("product_edit", self.product)
        self.assertContains(self.client.get(self.url("product_detail", self.product)), "Change to purchased stock")
        preview = self.client.get(url + "?replace=1")
        self.assertContains(preview, "Create and switch")
        self.assertEqual(preview.context["issues"], [])
        data = {"operation": "replacement_complete", "version": preview.context["version"],
                "workspace_revision": self.client.session[KEY]["revision"], "replacement_version": ""}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.product.refresh_from_db()
        replacement = Product.objects.get(replaces=self.product)
        self.assertFalse(self.product.is_active)
        self.assertTrue(self.product.made_to_order)
        self.assertTrue(replacement.is_active and replacement.featured)
        self.assertFalse(replacement.made_to_order)
        self.assertIsNotNone(replacement.replacement_completed_at)
        self.assertEqual(replacement.name, self.product.name)
        self.assertEqual(replacement.variants.count(), 2)
        self.assertEqual(replacement.variants.get(name="Large").size, other.size)
        self.assertEqual(replacement.default_variant.selling_price, original.selling_price)
        self.assertEqual(replacement.default_variant.cost_price, 0)
        self.assertNotEqual(replacement.default_variant.sku, original.sku)
        self.assertTrue(replacement.default_variant.primary_barcode)
        self.assertFalse(StockLevel.objects.filter(variant__product=replacement).exists())
        line.refresh_from_db()
        self.assertEqual(line.variant_id, original.pk)
        self.assertTrue(line.variant.product.made_to_order)
        self.assertFalse(check_product_deletion(self.product).can_delete)
        self.assertEqual(self.client.post(self.url("product_toggle", self.product), {
            "target_status": "restore", "workspace_revision": data["workspace_revision"]}).status_code, 302)
        self.product.refresh_from_db()
        self.assertFalse(self.product.is_active)
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertEqual(Product.objects.filter(replaces=self.product).count(), 1)

    def test_stocked_replacement_waits_for_held_sale(self):
        from apps.sales.models import SuspendedSale
        self.choose(self.owner)
        self.product.made_to_order = True
        self.product.save()
        hold = SuspendedSale.objects.create(store=self.branch, warehouse=self.warehouse,
            cart=[{"variant_id": self.product.default_variant.pk, "quantity": "1"}])
        url = self.url("product_edit", self.product)
        preview = self.client.get(url + "?replace=1")
        self.assertContains(preview, "Complete or discard held sales.")
        data = {"operation": "replacement_complete", "version": preview.context["version"],
                "workspace_revision": self.client.session[KEY]["revision"], "replacement_version": ""}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertFalse(Product.objects.filter(replaces=self.product).exists())
        data["operation"] = "replacement_prepare"
        self.assertEqual(self.client.post(url, data).status_code, 302)
        draft = Product.objects.get(replaces=self.product)
        self.assertFalse(draft.is_active)
        self.assertFalse(draft.variants.filter(is_active=True).exists())
        self.assertEqual(self.client.post(self.url("product_toggle", draft), {
            "target_status": "restore", "workspace_revision": data["workspace_revision"]}).status_code, 302)
        draft.refresh_from_db()
        self.assertFalse(draft.is_active)
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_active)
        hold.delete()
        preview = self.client.get(url + "?replace=1")
        self.assertEqual(preview.context["issues"], [])
        data.update(operation="replacement_complete", version=preview.context["version"],
                    replacement_version=preview.context["replacement_version"])
        self.assertEqual(self.client.post(url, data).status_code, 302)
        draft.refresh_from_db()
        self.assertTrue(draft.is_active)

    def test_stocked_replacement_requires_owner_and_tenant(self):
        self.product.made_to_order = True
        self.product.save()
        for action in ("update", "create", "activate", "deactivate"):
            self.grant_action(action)
        self.choose()
        self.assertEqual(self.client.get(self.url("product_edit", self.product) + "?replace=1").status_code, 403)
        self.choose(self.owner)
        self.assertEqual(self.client.get(self.url("product_edit", self.foreign) + "?replace=1").status_code, 404)

    def test_stocked_replacement_waits_for_online_order_and_unpublishes_original(self):
        from uuid import uuid4
        from apps.commerce.models import OrderRequest, OrderLine
        from apps.customers.models import CustomerStorefront, CustomerCatalogListing
        self.choose(self.owner)
        self.product.made_to_order = True
        self.product.save()
        variant = self.product.default_variant
        shop = CustomerStorefront.objects.create(business=self.business, branch=self.branch,
                                                 display_name="Pilot storefront", published=True)
        listing = CustomerCatalogListing.objects.create(storefront=shop, variant=variant,
                                                        published=True, price_mode="retail")
        order = OrderRequest.objects.create(submission_key=uuid4(), buyer=self.staff, storefront=shop,
                                            business=self.business, branch=self.branch, kind="rfq", method="pickup")
        order_line = OrderLine.objects.create(order=order, variant=variant, name=self.product.name,
                                               unit="cpu", quantity=1, price_kind="quote")
        url = self.url("product_edit", self.product)
        preview = self.client.get(url + "?replace=1")
        self.assertContains(preview, "Complete or cancel open online orders")
        order.status = "cancelled"
        order.save(update_fields=["status"])
        preview = self.client.get(url + "?replace=1")
        self.assertEqual(preview.context["issues"], [])
        self.assertEqual(self.client.post(url, {
            "operation": "replacement_complete", "version": preview.context["version"],
            "workspace_revision": self.client.session[KEY]["revision"], "replacement_version": ""
        }).status_code, 302)
        listing.refresh_from_db()
        self.assertFalse(listing.published)
        replacement = Product.objects.get(replaces=self.product)
        self.assertFalse(CustomerCatalogListing.objects.filter(variant__product=replacement).exists())
        order_line.refresh_from_db()
        self.assertEqual(order_line.variant_id, variant.pk)
