from decimal import Decimal
from io import BytesIO
from tempfile import TemporaryDirectory

from PIL import Image

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import AccountAppearance
from apps.accounts.models import BusinessEntityMembership, UserStoreAssignment
from apps.catalog.models import Category, Product, ProductVariant, UnitOfMeasurement
from apps.core.models import BusinessSubscription
from apps.core.test_sidebar import FULL_WORKSPACE, full_workspace
from apps.stores.business_workspace_session import KEY
from apps.stores.models import Store
from .models import (Customer, CustomerCatalogListing, CustomerConnectionSettings, CustomerCreditPolicy,
                     CustomerPortalProfile, CustomerRelationship, CustomerStorefront)

User = get_user_model()


@override_settings(**{**FULL_WORKSPACE, "ERP_CUSTOMER_PORTAL_ENABLED": True,
                      "ERP_CUSTOMER_DISCOVERY_ENABLED": True, "DEBUG": True, "APP_ENV": "test"})
@skipUnlessDBFeature("has_select_for_update")
class CustomerDiscoveryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner, cls.business, cls.branch, cls.plan = full_workspace()
        cls.business.tin = "INTERNAL-TAX-NUMBER"
        cls.business.save(update_fields=["tin"])
        cls.other_owner = User.objects.create_user(username="other-seller", email="other@example.test")
        cls.other = create_business_entity(owner=cls.other_owner, code="OTHER", registered_name="Secret other business")
        cls.other_branch = Store.objects.create(business_entity=cls.other, code="OTHER", name="Other branch")
        BusinessSubscription.objects.create(business=cls.other, plan=cls.plan, starts_at=timezone.now(), is_active=True)
        cls.buyer = User.objects.create_user(username="buyer", email="buyer@example.test")
        cls.profile = CustomerPortalProfile.objects.create(user=cls.buyer, portal_only=True)
        cls.customer = Customer.objects.create(business_entity=cls.business, name="Existing trade customer")
        cls.invitation = CustomerConnectionSettings.objects.create(business=cls.business, accepting=True)
        cls.variant = cls.product(cls.business, "Visible detergent")
        cls.unlisted = cls.product(cls.business, "Unlisted private item")
        cls.foreign = cls.product(cls.other, "Foreign confidential item")
        cls.hidden = CustomerStorefront.objects.create(
            business=cls.other, branch=cls.other_branch, display_name="Unpublished wholesale shop")

    @classmethod
    def product(cls, business, name):
        category, _ = Category.objects.get_or_create(business_entity=business, name="Retail", defaults={"code": "RET"})
        unit, _ = UnitOfMeasurement.objects.get_or_create(business_entity=business, name="Piece", defaults={"abbreviation": "pc"})
        item = Product.objects.create(business_entity=business, name=name, category=category, base_unit=unit,
                                      description="PRIVATE SUPPLIER INSTRUCTIONS")
        return ProductVariant.objects.create(product=item, sku="SKU-" + str(item.pk), is_default=True,
                                             cost_price=Decimal("12.34"), selling_price=Decimal("50.00"),
                                             wholesale_price=Decimal("40.00"))

    def url(self, name, *args):
        return reverse("customer_portal:" + name, args=args)

    def owner_login(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})
        return self.client.session[KEY]["revision"]

    def current_form(self):
        response = self.client.get(self.url("storefront"))
        self.assertEqual(response.status_code, 200, response.content[:200])
        return {"workspace_revision": response.context["revision"], "version": response.context["version"]}

    def setup_store(self, **changes):
        payload = {**self.current_form(), "display_name": "Alexis Minimart", "description": "Wholesale groceries",
                   "branch": self.branch.pk, "published": "on", "accept_requests": "on", **changes}
        return self.client.post(self.url("storefront_settings"), payload)

    def publish_item(self, items=None, **changes):
        payload = {**self.current_form(), "items": items or [self.variant.pk],
                   "operation": "publish", "price_mode": "both", **changes}
        return self.client.post(self.url("storefront_publish"), payload)

    def shop(self, *, mode="both"):
        row = CustomerStorefront.objects.create(business=self.business, branch=self.branch,
                                                display_name="Alexis Minimart", published=True, accept_requests=True)
        CustomerCatalogListing.objects.create(storefront=row, variant=self.variant, published=True, price_mode=mode)
        return row

    def review_connection(self, row, decision, customer=None):
        rev = self.owner_login()
        data = {"workspace_revision": rev, "decision": decision}
        if customer:
            data["customer"] = customer.pk
        return self.client.post(self.url("decide", row.pk), data)

    def test_owner_publish_search_and_buyer_projection(self):
        self.owner_login()
        self.assertContains(self.client.get(self.url("manage")), self.url("storefront"))
        self.assertFalse(CustomerStorefront.objects.filter(business=self.business).exists())
        self.assertRedirects(self.setup_store(), self.url("storefront"))
        shop = CustomerStorefront.objects.get(business=self.business)
        page = self.client.get(self.url("storefront"), {"q": "Visible"})
        self.assertContains(page, self.variant.product.name)
        self.assertNotContains(page, self.unlisted.product.name)
        self.assertNotContains(page, self.foreign.product.name)
        self.assertRedirects(self.publish_item(), self.url("storefront"))
        self.client.force_login(self.buyer)
        self.assertContains(self.client.get(self.url("home")), "Discover businesses")
        discovery = self.client.get(self.url("discover"), {"q": "Alexis"})
        self.assertContains(discovery, shop.display_name)
        self.assertNotContains(discovery, self.hidden.display_name)
        self.assertNotContains(discovery, self.business.tin)
        self.assertEqual(self.client.get(self.url("catalog", self.hidden.pk)).status_code, 404)
        catalog = self.client.get(self.url("catalog", shop.pk))
        self.assertContains(catalog, self.variant.product.name)
        self.assertContains(catalog, "50.00")
        for private in ("40.00", "12.34", "PRIVATE SUPPLIER INSTRUCTIONS", self.variant.sku,
                        self.unlisted.product.name, self.foreign.product.name, str(self.invitation.code)):
            self.assertNotContains(catalog, private)
        self.assertNotContains(self.client.get(self.url("catalog", shop.pk), {"q": "missing"}), self.variant.product.name)
        self.assertEqual(self.client.get(self.url("storefront")).status_code, 403)
        self.assertEqual(self.client.get(reverse("catalog:product_list")).status_code, 403)

    def test_marketing_video_only_for_current_published_product(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.catalog import marketing_video
        from apps.catalog.tests.video_fixtures import VIDEO_MP4

        shop = self.shop()
        product = self.variant.product
        url = self.url("catalog_product", shop.pk, product.pk)
        video = url + "?video=1"
        with TemporaryDirectory() as directory, override_settings(PRIVATE_PRODUCT_VIDEO_ROOT=directory):
            key = marketing_video.save_upload(SimpleUploadedFile("demo.mp4", VIDEO_MP4))
            Product.objects.filter(pk__in=[product.pk, self.unlisted.product_id, self.foreign.product_id]).update(
                marketing_video_key=key)
            self.assertEqual(self.client.get(video).status_code, 302)
            self.client.force_login(self.buyer)
            page = self.client.get(self.url("catalog", shop.pk))
            self.assertContains(page, "catalog-video-badge")
            self.assertNotContains(page, "<video")
            self.assertNotContains(page, key)
            self.assertContains(self.client.get(url), "Product video")
            fragment = self.client.get(url, {"fragment": "1"}).json()["html"]
            self.assertIn(video, fragment)
            self.assertIn('preload="none"', fragment)
            self.assertNotIn("autoplay", fragment)
            self.assertNotIn(key, fragment)
            response = self.client.get(video, HTTP_RANGE="bytes=-12")
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response["Content-Type"], "video/mp4")
            self.assertEqual(response["Accept-Ranges"], "bytes")
            self.assertEqual(response["X-Content-Type-Options"], "nosniff")
            self.assertIn("no-store", response["Cache-Control"])
            self.assertEqual(b"".join(response.streaming_content), VIDEO_MP4[-12:])
            self.assertEqual(self.client.head(video)["Content-Length"], str(len(VIDEO_MP4)))
            self.assertEqual(self.client.get(video, HTTP_RANGE="bytes=999999-").status_code, 416)
            response = self.client.get(video)
            self.assertEqual(b"".join(response.streaming_content), VIDEO_MP4)
            for item in (self.unlisted, self.foreign):
                self.assertEqual(self.client.get(self.url("catalog_product", shop.pk, item.product_id) + "?video=1").status_code, 404)
            self.assertEqual(self.client.get(self.url("catalog_product", self.hidden.pk, self.foreign.product_id) + "?video=1").status_code, 404)
            listing = CustomerCatalogListing.objects.get(storefront=shop, variant=self.variant)
            listing.published = False
            listing.save(update_fields=["published"])
            self.assertEqual(self.client.get(video).status_code, 404)
            listing.published = True
            listing.save(update_fields=["published"])
            ProductVariant.objects.filter(pk=self.variant.pk).update(is_active=False)
            self.assertEqual(self.client.get(video).status_code, 404)
            ProductVariant.objects.filter(pk=self.variant.pk).update(is_active=True)
            self.plan.modules.remove("aes.retail.catalog")
            self.assertEqual(self.client.get(video).status_code, 404)
            self.plan.modules.add("aes.retail.catalog")
            Product.objects.filter(pk=product.pk).update(marketing_video_key="")
            self.assertNotContains(self.client.get(url), "Product video")
            self.assertEqual(self.client.get(video).status_code, 404)

    def test_connection_requires_approval_and_trade_classification(self):
        shop = self.shop()
        self.client.force_login(self.buyer)
        url = self.url("connect", shop.pk)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url, {"name": "Ana", "status": "approved"}).status_code, 403)
        for _ in range(2):
            self.assertRedirects(self.client.post(url, {"name": "Ana's Store"}), self.url("catalog", shop.pk))
        row = CustomerRelationship.objects.get()
        self.assertEqual((row.status, row.customer_id), ("pending", None))
        self.assertNotContains(self.client.get(self.url("catalog", shop.pk)), "40.00")
        self.review_connection(row, "link", self.customer)
        self.client.force_login(self.buyer)
        self.assertNotContains(self.client.get(self.url("catalog", shop.pk)), "40.00")
        CustomerCreditPolicy.objects.create(customer=self.customer, classification="reseller",
                                           currency_symbol=self.branch.currency_symbol, updated_by=self.owner)
        self.assertContains(self.client.get(self.url("catalog", shop.pk)), "40.00")
        self.assertFalse(BusinessEntityMembership.objects.filter(user=self.buyer).exists())
        self.assertFalse(UserStoreAssignment.objects.filter(user=self.buyer).exists())
        self.review_connection(row, "suspend")
        self.client.force_login(self.buyer)
        self.assertNotContains(self.client.get(self.url("catalog", shop.pk)), "40.00")

    def test_scope_stale_and_inactive_publication(self):
        self.owner_login()
        self.assertRedirects(self.setup_store(branch=self.other_branch.pk), self.url("storefront"))
        self.assertFalse(CustomerStorefront.objects.filter(business=self.business).exists())
        self.setup_store()
        shop = CustomerStorefront.objects.get(business=self.business)
        self.assertEqual(self.publish_item([self.foreign.pk]).status_code, 403)
        self.assertEqual(self.publish_item(version="stale").status_code, 403)
        self.assertFalse(CustomerCatalogListing.objects.exists())
        self.publish_item()
        self.client.force_login(self.buyer)
        self.assertContains(self.client.get(self.url("catalog", shop.pk)), self.variant.product.name)
        ProductVariant.objects.filter(pk=self.variant.pk).update(is_active=False)
        self.assertNotContains(self.client.get(self.url("catalog", shop.pk)), self.variant.product.name)
        self.owner_login()
        self.assertEqual(self.publish_item().status_code, 403)
        self.assertRedirects(self.publish_item(operation="unpublish"), self.url("storefront"))
        ProductVariant.objects.filter(pk=self.variant.pk).update(is_active=True)
        self.client.force_login(self.buyer)
        self.assertNotContains(self.client.get(self.url("catalog", shop.pk)), self.variant.product.name)

    def test_revocation_subscription_and_flags(self):
        shop = self.shop(mode="quote")
        self.client.force_login(self.buyer)
        page = self.client.get(self.url("catalog", shop.pk))
        self.assertContains(page, "Price on request")
        self.assertNotContains(page, "50.00")
        CustomerConnectionSettings.objects.filter(pk=self.invitation.pk).update(accepting=False)
        self.assertEqual(self.client.post(self.url("connect", shop.pk), {"name": "Ana"}).status_code, 403)
        self.assertFalse(CustomerRelationship.objects.exists())
        self.assertContains(self.client.get(self.url("catalog", shop.pk)), self.variant.product.name)
        with override_settings(ERP_CUSTOMER_DISCOVERY_ENABLED=False):
            self.assertEqual(self.client.get(self.url("discover")).status_code, 403)
            self.assertNotContains(self.client.get(self.url("home")), "Discover businesses")
        self.plan.modules.remove("aes.retail.catalog")
        self.assertEqual(self.client.get(self.url("catalog", shop.pk)).status_code, 404)
        self.assertNotContains(self.client.get(self.url("discover")), shop.display_name)
        self.plan.modules.add("aes.retail.catalog")
        CustomerStorefront.objects.filter(pk=shop.pk).update(published=False)
        self.assertEqual(self.client.get(self.url("catalog", shop.pk)).status_code, 404)
        self.assertNotContains(self.client.get(self.url("discover")), shop.display_name)

    def test_published_item_cannot_be_moved_to_another_business_and_leak(self):
        shop = self.shop()
        # A corrupt/administratively reassigned variant can't be projected by the old storefront.
        Product.objects.filter(pk=self.variant.product_id).update(business_entity=self.other)
        self.client.force_login(self.buyer)
        self.assertNotContains(self.client.get(self.url("catalog", shop.pk)), self.variant.product.name)


    def test_catalog_page_sizes_and_bulk_publication(self):
        shop = self.shop()
        self.owner_login()
        ProductVariant._base_manager.bulk_create([
            ProductVariant(product=self.variant.product, business_key=self.business.pk,
                           name=f"Large {index:04}", sku=f"PAGE-{index:04}",
                           selling_price=Decimal("50.00"), wholesale_price=Decimal("40.00"))
            for index in range(1001)
        ], batch_size=200)
        url = self.url("storefront")
        for size in ("25", "50", "100", "500", "1000", "9999", "invalid", ""):
            with self.subTest(size=size):
                response = self.client.get(url, {"q": "PAGE-", "status": "unpublished", "per_page": size})
                expected = int(size) if size in {"25", "50", "100", "500", "1000"} else 25
                page = response.context["page"]
                self.assertEqual(response.status_code, 200)
                self.assertEqual(page.paginator.per_page, expected)
                self.assertEqual(len(page.object_list), expected)
                self.assertEqual(page.paginator.count, 1001)
                self.assertContains(response, f"per_page={expected}&amp;page=2")
                self.assertContains(response, "status=unpublished")
        response = self.client.get(url, {"q": "PAGE-", "per_page": "1000", "page": "2"})
        self.assertEqual(len(response.context["page"].object_list), 1)
        self.assertContains(response, "Showing 1001–1001 of 1001 records")
        self.assertContains(response, 'value="1000" selected')
        response = self.client.get(url, {"q": "PAGE-", "per_page": "1000"})
        selected = [item.pk for item in response.context["page"]]
        navigation = {"q": "PAGE-", "status": "unpublished", "per_page": "1000", "page": "1"}
        payload = {**self.current_form(), **navigation, "selected_items": ",".join(map(str, selected)),
                   "operation": "publish", "price_mode": "both"}
        response = self.client.post(self.url("storefront_publish"), payload)
        self.assertRedirects(response, url + "?q=PAGE-&status=unpublished&per_page=1000&page=1")
        self.assertEqual(shop.listings.filter(variant_id__in=selected, published=True, price_mode="both").count(), 1000)
        self.assertEqual(shop.listings.count(), 1001)
        self.assertEqual(response.status_code, 302)

        for operation, mode in (("publish", "quote"), ("unpublish", "quote")):
            response = self.client.post(self.url("storefront_publish"), {
                **payload, **self.current_form(), "operation": operation, "price_mode": mode})
            self.assertEqual(response.status_code, 302)
            self.assertEqual(shop.listings.filter(variant_id__in=selected, published=operation == "publish",
                                                  price_mode=mode).count(), 1000)
        self.assertTrue(shop.listings.filter(variant=self.variant, published=True, price_mode="both").exists())
        self.assertEqual(shop.listings.count(), 1001)

    def test_compact_selection_rejects_invalid_or_foreign_items(self):
        shop = self.shop()
        self.owner_login()
        token = self.current_form()
        base = {**token, "operation": "publish", "price_mode": "both"}
        for selection in ("", "1,,2", "0", "01", "a", f"{self.variant.pk},{self.variant.pk}",
                          f"{self.unlisted.pk},{self.foreign.pk}", ",".join(map(str, range(1, 1002)))):
            with self.subTest(selection=selection[:80]):
                response = self.client.post(self.url("storefront_publish"), {**base, "selected_items": selection})
                self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.post(self.url("storefront_publish"), {
            **base, "items": [self.unlisted.pk], "selected_items": str(self.unlisted.pk)}).status_code, 403)
        self.assertEqual(shop.listings.count(), 1)


    def test_buyer_grouped_catalog_and_incremental_batches(self):
        shop = self.shop()
        category = Category.objects.create(business_entity=self.business, name="Snacks", code="SNK")
        private_category = Category.objects.create(business_entity=self.business, name="Internal only", code="INT")
        Product.objects.filter(pk=self.unlisted.product_id).update(category=private_category)
        snack = self.product(self.business, "Crackers")
        Product.objects.filter(pk=snack.product_id).update(category=category)
        # 27 distinct products share one category; two additional variants
        # must appear inside their parent card rather than duplicate the card.
        extra = [self.product(self.business, f"Bulk {index:02}") for index in range(26)]
        sizes = [ProductVariant.objects.create(product=self.variant.product, name=f"Size {size}",
            size=size, color="Blue", sku=f"SCROLL-{size}", selling_price=Decimal("50.00"),
            wholesale_price=Decimal("40.00")) for size in ("M", "L")]
        CustomerCatalogListing.objects.bulk_create([
            CustomerCatalogListing(storefront=shop, variant=variant, published=True, price_mode="both")
            for variant in extra + sizes
        ] + [CustomerCatalogListing(storefront=shop, variant=snack, published=True, price_mode="retail")])
        self.client.force_login(self.buyer)
        url = self.url("catalog", shop.pk)
        response = self.client.get(url)
        self.assertContains(response, 'id="catalog-load-more"')
        self.assertNotContains(response, ">Previous<")
        self.assertEqual(response.context["all_count"], 28)
        self.assertEqual(len(response.context["products"]), 24)
        self.assertEqual([(item["name"], item["count"]) for item in response.context["categories"]],
                         [("Retail", 27), ("Snacks", 1)])
        self.assertNotContains(response, private_category.name)
        self.assertNotContains(response, snack.product.name)
        self.assertNotContains(response, "40.00")
        self.assertNotContains(response, "SCROLL-")
        next_url = response.context["next_url"]
        fragment = self.client.get(next_url + "&fragment=1")
        self.assertEqual(fragment.status_code, 200)
        self.assertIn("no-store", fragment["Cache-Control"])
        data = fragment.json()
        self.assertEqual(data["total"], 28)
        self.assertIsNone(data["next_url"])
        self.assertEqual(data["html"].count('data-product='), 4)
        self.assertIn(snack.product.name, data["html"])
        self.assertIn('data-category=', data["html"])
        for private in ("40.00", "SCROLL-", self.unlisted.product.name, private_category.name, self.foreign.product.name):
            self.assertNotIn(private, data["html"])

        filtered = self.client.get(url, {"category": category.pk})
        self.assertEqual(filtered.context["page"].paginator.count, 1)
        self.assertContains(filtered, snack.product.name)
        self.assertNotContains(filtered, self.variant.product.name)
        self.assertEqual(self.client.get(url, {"q": "Snacks"}).context["page"].paginator.count, 1)
        response = self.client.get(url, {"q": "Bulk", "category": self.variant.product.category_id})
        self.assertEqual(response.context["page"].paginator.count, 26)
        self.assertIn(f"category={self.variant.product.category_id}", response.context["next_url"])
        self.assertIn("q=Bulk", response.context["next_url"])
        self.assertEqual(self.client.get(url, {"fragment": 1, "page": 99}).json()["html"], "")
        self.assertEqual(self.client.get(url, {"category": private_category.pk}).context["page"].paginator.count, 0)
        self.assertEqual(self.client.get(url, {"category": "invalid"}).status_code, 404)
        shop.published = False
        shop.save(update_fields=["published"])
        self.assertEqual(self.client.get(url, {"fragment": 1, "page": 2}).status_code, 404)

    def test_catalog_thumbnail_scope_and_product_fallback(self):
        shop = self.shop()
        listing = shop.listings.get(variant=self.variant)
        hidden_item = CustomerCatalogListing.objects.create(storefront=shop, variant=self.unlisted, published=False)
        foreign_item = CustomerCatalogListing.objects.create(storefront=self.hidden, variant=self.foreign, published=True)
        url = self.url("catalog_image", shop.pk, listing.pk)
        with TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            def photo(color):
                buffer = BytesIO()
                Image.new("RGB", (900, 600), color).save(buffer, format="PNG")
                return ContentFile(buffer.getvalue())

            self.variant.product.image.save("parent-private-name.png", photo("red"))
            self.variant.image.save("variant-private-name.png", photo("blue"))
            self.client.force_login(self.buyer)
            response = self.client.get(self.url("catalog", shop.pk))
            self.assertContains(response, url)
            self.assertNotContains(response, "variant-private-name")
            self.assertNotContains(response, "parent-private-name")
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "image/webp")
            self.assertIn("no-store", response["Cache-Control"])
            with Image.open(BytesIO(response.content)) as image:
                self.assertLessEqual(max(image.size), 640)
                self.assertGreater(image.getpixel((0, 0))[2], 200)
            self.variant.image.delete(save=True)
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            with Image.open(BytesIO(response.content)) as image:
                self.assertGreater(image.getpixel((0, 0))[0], 200)
            self.assertEqual(self.client.get(self.url("catalog_image", shop.pk, hidden_item.pk)).status_code, 404)
            self.assertEqual(self.client.get(self.url("catalog_image", shop.pk, foreign_item.pk)).status_code, 404)
            with override_settings(ERP_CUSTOMER_DISCOVERY_ENABLED=False):
                self.assertEqual(self.client.get(url).status_code, 403)
            ProductVariant.objects.filter(pk=self.variant.pk).update(is_active=False)
            self.assertEqual(self.client.get(url).status_code, 404)
            ProductVariant.objects.filter(pk=self.variant.pk).update(is_active=True)
            listing.published = False
            listing.save(update_fields=["published"])
            self.assertEqual(self.client.get(url).status_code, 404)
            self.client.logout()
            self.assertEqual(self.client.get(url).status_code, 302)


    def test_business_cards_link_only_visible_catalogs_and_use_published_photo(self):
        shop = self.shop()
        listing = shop.listings.get(variant=self.variant)
        ProductVariant._base_manager.filter(pk=self.variant.pk).update(image="variants/published.png")
        ProductVariant._base_manager.filter(pk=self.unlisted.pk).update(image="variants/unlisted.png")
        self.client.force_login(self.buyer)
        url = self.url("catalog", shop.pk)
        photo_url = self.url("catalog_image", shop.pk, listing.pk)
        discovery = self.client.get(self.url("discover"))
        self.assertContains(discovery, f'<a class="buyer-business-card" href="{url}"')
        self.assertContains(discovery, photo_url)
        self.assertNotContains(discovery, "variants/published.png")
        self.assertNotContains(discovery, "variants/unlisted.png")
        self.assertNotContains(discovery, self.hidden.display_name)
        connection = self.client.post(self.url("connect", shop.pk), {"name": "Demo Ana"})
        self.assertEqual(connection.status_code, 302)
        home = self.client.get(self.url("home"), {"connections": "1"})
        self.assertContains(home, f'<a class="buyer-business-card" href="{url}"')
        self.assertContains(home, "Pending approval")
        self.assertContains(home, photo_url)
        listing.published = False
        listing.save(update_fields=["published"])
        self.assertNotContains(self.client.get(self.url("home"), {"connections": "1"}), photo_url)
        shop.published = False
        shop.save(update_fields=["published"])
        home = self.client.get(self.url("home"), {"connections": "1"})
        self.assertNotContains(home, url)
        self.assertContains(home, '<article class="buyer-business-card buyer-business-unavailable">')
        self.assertContains(home, "Pending approval")

    def test_buyer_appearance_persists_on_business_and_catalog_pages(self):
        shop = self.shop()
        self.client.force_login(self.buyer)
        appearance = reverse("accounts:appearance")
        home = self.client.get(self.url("home"))
        self.assertContains(home, 'id="appearanceToggle"')
        self.assertContains(home, 'aria-label="Appearance preferences"')
        response = self.client.get(appearance)
        self.assertTemplateUsed(response, "customer_portal/appearance.html")
        self.assertTemplateNotUsed(response, "base.html")
        self.assertNotContains(response, "Business workspace")
        self.assertEqual(self.client.post(appearance, {"action": "toggle", "mode": "dark"}).json(),
                         {"mode": "dark", "palette": "signature"})
        for url in (self.url("home"), self.url("discover"), self.url("catalog", shop.pk)):
            self.assertContains(self.client.get(url), 'data-bs-theme="dark"')
        response = self.client.post(appearance, {"palette": "emerald", "mode": "system", "action": "save"})
        self.assertRedirects(response, appearance)
        self.assertContains(self.client.get(self.url("catalog", shop.pk)), 'data-display-mode="system"')
        self.assertContains(self.client.get(self.url("home")), 'data-palette="emerald"')
        self.assertFalse(AccountAppearance.objects.filter(user=self.owner).exists())
        self.assertEqual(self.client.get(self.url("manage")).status_code, 403)

    def test_compact_storefront_header_preserves_connection_and_description(self):
        shop = self.shop()
        shop.display_name = "ALEXIS MINIMART"
        shop.description = "  Alexis   Minimart  "
        shop.save(update_fields=["display_name", "description"])
        self.client.force_login(self.buyer)
        url = self.url("catalog", shop.pk)
        response = self.client.get(url)
        self.assertContains(response, '<h1 id="catalog-storefront-name">ALEXIS MINIMART</h1>', html=True)
        self.assertNotContains(response, 'class="catalog-description"')
        self.assertNotContains(response, 'class="catalog-hero"')
        self.assertContains(response, 'id="connection-name"')
        self.assertContains(response, "Request trade link")

        shop.description = "Local groceries, supplies and bulk replenishment."
        shop.save(update_fields=["description"])
        response = self.client.get(url)
        self.assertContains(response, shop.description)
        self.assertRedirects(self.client.post(self.url("connect", shop.pk), {"name": "Demo Ana"}), url)
        response = self.client.get(url)
        self.assertContains(response, "catalog-status-pending")
        self.assertNotContains(response, 'id="connection-name"')
        relation = CustomerRelationship.objects.get(business=self.business, profile=self.profile)
        self.review_connection(relation, "link", self.customer)
        self.client.force_login(self.buyer)
        response = self.client.get(url)
        self.assertContains(response, "catalog-status-approved")
        self.assertContains(response, shop.description)


    def test_product_picker_shows_only_published_variant_combinations(self):
        shop = self.shop()
        product = self.variant.product
        self.variant.size, self.variant.color = "S", "Red"
        self.variant.save(update_fields=["size", "color"])
        blue = ProductVariant.objects.create(product=product, name="Medium Blue", size="M", color="Blue",
            sku="PRIVATE-BLUE-SKU", selling_price=Decimal("60"), wholesale_price=Decimal("45"))
        hidden = ProductVariant.objects.create(product=product, name="Hidden Green", size="XL", color="Green",
            sku="PRIVATE-GREEN", selling_price=Decimal("65"))
        disabled = ProductVariant.objects.create(product=product, name="Inactive Pink", size="XS", color="Pink",
            sku="PRIVATE-PINK", selling_price=Decimal("55"), is_active=False)
        CustomerCatalogListing.objects.create(storefront=shop, variant=blue, published=True, price_mode="both")
        CustomerCatalogListing.objects.create(storefront=shop, variant=hidden, published=False, price_mode="retail")
        CustomerCatalogListing.objects.create(storefront=shop, variant=disabled, published=True, price_mode="retail")
        self.client.force_login(self.buyer)
        catalog = self.client.get(self.url("catalog", shop.pk))
        self.assertEqual(catalog.context["all_count"], 1)
        self.assertEqual(catalog.context["products"][0]["option_count"], 2)
        self.assertContains(catalog, "From")
        self.assertContains(catalog, "Choose options")
        self.assertEqual(self.client.get(self.url("catalog", shop.pk), {"q": "Blue"}).context["all_count"], 1)
        self.assertEqual(self.client.get(self.url("catalog", shop.pk), {"q": "Green"}).context["page"].paginator.count, 0)
        url = self.url("catalog_product", shop.pk, product.pk)
        page = self.client.get(url)
        self.assertContains(page, "data-picker-variant")
        self.assertContains(page, 'data-size="S"')
        self.assertContains(page, 'data-color="Blue"')
        self.assertContains(page, "60.00")
        self.assertNotContains(page, "45.00")
        self.assertNotContains(page, "PRIVATE-BLUE-SKU")
        self.assertNotContains(page, "PRIVATE SUPPLIER INSTRUCTIONS")
        self.assertNotContains(page, "Hidden Green")
        self.assertNotContains(page, "Inactive Pink")
        fragment = self.client.get(url, {"fragment": 1})
        self.assertIn("no-store", fragment["Cache-Control"])
        self.assertIn('data-color="Blue"', fragment.json()["html"])
        self.assertEqual(self.client.get(self.url("catalog_product", shop.pk, self.foreign.product_id)).status_code, 404)
        self.assertEqual(self.client.get(self.url("catalog_product", shop.pk, self.unlisted.product_id)).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)
