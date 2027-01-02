from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import Category, Product, ProductVariant, UnitOfMeasurement
from apps.core.action_registry import COMMERCE
from apps.core.test_sidebar import FULL_WORKSPACE, full_workspace
from apps.customers.models import (Customer, CustomerCatalogListing, CustomerCreditPolicy,
                                  CustomerPortalProfile, CustomerRelationship, CustomerStorefront)
from apps.inventory.models import StockMovement, StockLevel, StockReservation
from apps.sales.models import Sale
from apps.stores.business_workspace_session import KEY
from .models import Cart, CartLine, OrderNotice, OrderRequest, StorefrontOrdering

User = get_user_model()


@override_settings(**{**FULL_WORKSPACE, "ERP_CUSTOMER_PORTAL_ENABLED": True,
                      "ERP_CUSTOMER_DISCOVERY_ENABLED": True, "ERP_COMMERCE_ENABLED": True,
                      "DEBUG": True, "APP_ENV": "test"})
@skipUnlessDBFeature("has_select_for_update")
class CommerceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner, cls.business, cls.branch, cls.plan = full_workspace()
        cls.buyer = User.objects.create_user(username="buyer", email="buyer@example.test")
        cls.stranger = User.objects.create_user(username="stranger", email="stranger@example.test")
        profile = CustomerPortalProfile.objects.create(user=cls.buyer, portal_only=True)
        CustomerPortalProfile.objects.create(user=cls.stranger, portal_only=True)
        cls.customer = Customer.objects.create(business_entity=cls.business, name="Demo Ana")
        cls.connection = CustomerRelationship.objects.create(profile=profile, business=cls.business,
            customer=cls.customer, requested_name="Demo Ana", status="approved",
            reviewed_by=cls.owner, reviewed_at=timezone.now())
        cls.shop = CustomerStorefront.objects.create(business=cls.business, branch=cls.branch,
            display_name="Alexis Minimart", published=True)
        cls.settings = StorefrontOrdering.objects.create(storefront=cls.shop, branch=cls.branch, enabled=True)
        category = Category.objects.create(business_entity=cls.business, name="Grocery", code="GROC")
        unit = UnitOfMeasurement.objects.create(business_entity=cls.business, name="Piece", abbreviation="pc")
        for name, mode in [("Rice", "both"), ("Wholesale sack", "quote")]:
            product = Product.objects.create(business_entity=cls.business, name=name, category=category, base_unit=unit)
            variant = ProductVariant.objects.create(product=product, sku=name, is_default=True,
                cost_price=Decimal("5"), selling_price=Decimal("50"), wholesale_price=Decimal("40"))
            row = CustomerCatalogListing.objects.create(storefront=cls.shop, variant=variant, published=True,
                price_mode=mode)
            StockLevel.objects.create(warehouse=cls.branch.warehouses.get(is_default=True), variant=variant, quantity=1000)
            if mode == "both":
                cls.listing = row
            else:
                cls.quote = row

    def buyer_login(self):
        self.client.force_login(self.buyer)

    def owner_login(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})
        return self.client.session[KEY]["revision"]

    def delivery_photo(self):
        from io import BytesIO
        from tempfile import TemporaryDirectory
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        if not hasattr(self, "_delivery_photo_root"):
            temp = TemporaryDirectory()
            self.addCleanup(temp.cleanup)
            self._delivery_photo_root = temp.name
            override = override_settings(PRIVATE_CUSTOMER_UPLOAD_ROOT=temp.name)
            override.enable()
            self.addCleanup(override.disable)
        stream = BytesIO()
        Image.new("RGB", (8, 8), "blue").save(stream, "PNG")
        return SimpleUploadedFile("parcel.png", stream.getvalue(), content_type="image/png")

    def prepare_order(self, order, rev):
        endpoint = reverse("commerce:prepare", args=[order.reference])
        for expected, operation in (("queued", "start"), ("preparing", "prepared")):
            self.assertEqual(self.client.post(endpoint, {"workspace_revision": rev, "expected": expected, "operation": operation}).status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.preparation, "prepared")

    def post_reserved_order(self, order, rev, **extra):
        from apps.stores.models import POSTerminal
        terminal = POSTerminal.objects.get(store=self.branch)
        page = self.client.get(reverse("sales:pos"), {"online_order": str(order.reference)})
        self.assertContains(page, "Post order to sales")
        headers = {"HTTP_X_POS_WORKSPACE": rev}
        lease = self.client.post(reverse("sales:api_terminal_acquire"), {"terminal_id": terminal.pk},
                                 content_type="application/json", **headers)
        self.assertEqual(lease.status_code, 200, lease.content)
        headers.update(HTTP_X_POS_TERMINAL=str(terminal.pk), HTTP_X_POS_LEASE=lease.json()["token"])
        body = {"online_order": str(order.reference), "key": str(order.reference), **extra}
        endpoint = reverse("sales:api_checkout")
        result = self.client.post(endpoint, body, content_type="application/json", **headers)
        self.assertEqual(result.status_code, 200, result.content)
        again = self.client.post(endpoint, body, content_type="application/json", **headers)
        self.assertEqual(again.status_code, 200, again.content)
        self.assertTrue(again.json()["duplicate"])
        order.refresh_from_db()
        self.assertIsNotNone(order.sale_id)
        self.assertFalse(StockReservation.objects.filter(reference_type="online_order", reference_id=str(order.pk)).exists())
        return order.sale

    def url(self, name, *args):
        return reverse("customer_portal:" + name, args=args)

    def add(self, row=None, qty="2", **extra):
        return self.client.post(self.url("cart_change", self.shop.pk), {
            "listing": (row or self.listing).pk, "operation": "add", "quantity": qty, **extra},
            HTTP_ACCEPT="application/json")

    def submit(self, revision=None, kind="rfq", **extra):
        if kind == "order":
            from .services import order_price_token, view_cart
            basket, lines = view_cart(self.buyer, self.shop)
            extra = {"agree_price": "on", "price_token": order_price_token(self.buyer, self.shop, basket, lines), **extra}
        return self.client.post(self.url("order_submit", self.shop.pk), {
            "revision": str(revision or Cart.objects.get(buyer=self.buyer).revision),
            "kind": kind, "method": "pickup", "contact": "Demo contact", **extra})

    def test_cart_request_review_history_and_no_posting(self):
        self.buyer_login()
        sales, movements = Sale.objects.count(), StockMovement.objects.count()
        self.assertContains(self.client.get(self.url("catalog", self.shop.pk)), "data-product-open")
        self.assertContains(self.client.get(self.url("catalog_product", self.shop.pk, self.listing.variant.product_id)), "data-cart-add")
        self.assertEqual(self.add().json()["count"], 1)
        self.assertContains(self.client.get(self.url("cart", self.shop.pk)), "Rice")
        token = Cart.objects.get().revision
        self.assertEqual(self.submit(token).status_code, 302)
        order = OrderRequest.objects.get()
        self.assertEqual(order.customer, self.customer)
        self.assertEqual(order.lines.get().quantity, Decimal("2"))
        self.assertEqual(order.lines.get().reference_price, Decimal("50"))
        self.assertEqual(self.submit(token).status_code, 302)
        self.assertEqual(OrderRequest.objects.count(), 1)
        self.assertFalse(CartLine.objects.exists())
        self.assertContains(self.client.get(self.url("order_history")), order.number)
        self.assertContains(self.client.get(self.url("order_detail", order.reference)), "Rice")
        rev = self.owner_login()
        self.assertContains(self.client.get(reverse("commerce:queue")), order.number)
        self.assertContains(self.client.get(reverse("commerce:detail", args=[order.reference])), "Rice")
        self.assertEqual(self.client.post(reverse("commerce:review", args=[order.reference]), {
            "workspace_revision": rev, "operation": "review", "expected": "submitted", "note": "Checking"}).status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.status, "review")
        self.buyer_login()
        self.assertContains(self.client.get(self.url("order_detail", order.reference)), "Checking")
        self.client.post(self.url("order_cancel", order.reference), {"expected": "review"})
        order.refresh_from_db()
        self.assertEqual(order.status, "cancelled")
        self.assertEqual((Sale.objects.count(), StockMovement.objects.count()), (sales, movements))

    def test_open_ordering_and_entitlement(self):
        self.client.force_login(self.stranger)
        self.assertEqual(self.add().status_code, 200)
        from .services import order_price_token, view_cart
        basket, lines = view_cart(self.stranger, self.shop)
        response = self.client.post(self.url("order_submit", self.shop.pk), {
            "revision": str(basket.revision), "kind": "order", "method": "pickup", "contact": "Retail buyer",
            "agree_price": "on", "price_token": order_price_token(self.stranger, self.shop, basket, lines)})
        self.assertEqual(response.status_code, 302)
        order = OrderRequest.objects.get(buyer=self.stranger)
        self.assertIsNone(order.customer_id)
        self.assertIsNone(order.relationship_id)
        self.assertEqual(order.lines.get().reference_price, Decimal("50"))
        self.assertFalse(CustomerRelationship.objects.filter(profile__user=self.stranger).exists())
        basket.delete()
        self.buyer_login()
        self.settings.enabled = False
        self.settings.save()
        self.assertEqual(self.add().status_code, 403)
        self.settings.enabled = True
        self.settings.save()
        self.plan.modules.remove(COMMERCE)
        self.assertEqual(self.add().status_code, 403)
        self.assertFalse(Cart.objects.exists())

    def test_quantity_revision_price_and_buyer_scope(self):
        self.buyer_login()
        for qty in ("0", "-1", "1.5", "1e3", "1000001"):
            self.assertEqual(self.add(qty=qty).status_code, 400, qty)
        self.assertEqual(self.add(price="1").status_code, 403)
        self.assertEqual(self.add(qty="4").status_code, 200)
        token = Cart.objects.get().revision
        self.assertEqual(self.add(qty="2").status_code, 200)
        self.submit(token)
        self.assertFalse(OrderRequest.objects.exists())
        self.assertEqual(self.add(self.quote).status_code, 200)
        self.submit(kind="order")
        self.assertFalse(OrderRequest.objects.exists())
        self.submit()
        order = OrderRequest.objects.get()
        self.assertEqual(order.lines.count(), 2)
        self.assertIsNone(order.lines.get(variant=self.quote.variant).reference_price)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.url("order_detail", order.reference)).status_code, 404)
        self.assertEqual(self.client.post(self.url("order_cancel", order.reference), {"expected": "submitted"}).status_code, 404)
        self.assertNotContains(self.client.get(self.url("order_history")), order.number)

    def test_trade_reference_and_owner_configuration(self):
        rev = self.owner_login()
        endpoint = reverse("commerce:configure")
        self.assertEqual(self.client.post(endpoint, {"workspace_revision": "stale", "enabled": "on"}).status_code, 403)
        self.assertEqual(self.client.post(endpoint, {"workspace_revision": rev, "enabled": "on", "pickup": "on"}).status_code, 302)
        CustomerCreditPolicy.objects.create(customer=self.customer, classification="reseller",
                                          currency_symbol=self.branch.currency_symbol, updated_by=self.owner)
        self.buyer_login()
        self.assertEqual(self.add().status_code, 200)
        self.submit()
        self.assertEqual(OrderRequest.objects.get().lines.get().reference_price, Decimal("40"))

    def test_unpublished_item_and_stale_cart_edit(self):
        self.buyer_login()
        self.assertEqual(self.add().status_code, 200)
        basket = Cart.objects.get()
        old = basket.revision
        self.assertEqual(self.add().status_code, 200)
        self.assertEqual(self.client.post(self.url("cart_change", self.shop.pk), {
            "listing": self.listing.pk, "operation": "set", "quantity": "1", "revision": str(old)},
            HTTP_ACCEPT="application/json").status_code, 400)
        self.listing.published = False
        self.listing.save()
        self.assertEqual(self.add().status_code, 404)
        self.submit()
        self.assertFalse(OrderRequest.objects.exists())
        self.assertContains(self.client.get(self.url("cart", self.shop.pk)), "Unavailable item")
        basket.refresh_from_db()
        self.assertEqual(self.client.post(self.url("cart_change", self.shop.pk), {
            "listing": self.listing.pk, "operation": "remove", "revision": str(basket.revision)},
            HTTP_ACCEPT="application/json").status_code, 200)
        self.assertFalse(CartLine.objects.exists())

    def test_seller_scope_and_approval_revocation(self):
        from apps.stores.models import Store, Warehouse
        self.buyer_login()
        self.add()
        self.submit()
        order = OrderRequest.objects.get()
        self.connection.status = "suspended"
        self.connection.save()
        self.assertEqual(self.add().status_code, 403)
        self.assertContains(self.client.get(self.url("order_history")), order.number)
        branch = Store.objects.create(business_entity=self.business, code="OTHER", name="Other branch")
        Warehouse.objects.create(store=branch, code="FLOOR", name="Other sales floor", is_default=True)
        self.owner_login()
        self.client.post(reverse("stores:workspace_switch"), {"branch": branch.pk})
        response = self.client.get(reverse("commerce:queue"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page"].paginator.count, 0)
        self.assertEqual(self.client.get(reverse("commerce:detail", args=[order.reference])).status_code, 404)
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.get(reverse("commerce:queue")).status_code, 403)

    def test_foreign_listing_never_enters_cart(self):
        from apps.accounts.business_access import create_business_entity
        from apps.stores.models import Store
        owner = User.objects.create_user(username="other-owner", email="other@example.test")
        other = create_business_entity(owner=owner, code="FOREIGN", registered_name="Other seller")
        branch = Store.objects.create(business_entity=other, code="FOREIGN", name="Other branch")
        shop = CustomerStorefront.objects.create(business=other, branch=branch, display_name="Other seller", published=True)
        category = Category.objects.create(business_entity=other, name="Other category", code="OTH")
        unit = UnitOfMeasurement.objects.create(business_entity=other, name="Piece", abbreviation="pc")
        product = Product.objects.create(business_entity=other, category=category, base_unit=unit, name="Other product")
        variant = ProductVariant.objects.create(product=product, sku="other", is_default=True, selling_price=Decimal("20"))
        listing = CustomerCatalogListing.objects.create(storefront=shop, variant=variant, published=True, price_mode="retail")
        self.buyer_login()
        self.assertEqual(self.add(listing).status_code, 404)
        self.assertFalse(Cart.objects.exists())

    @override_settings(ERP_UNIFIED_PERMISSIONS_ENABLED=True)
    def test_position_permission_editor_and_seller_menu(self):
        import json
        from apps.accounts.models import BusinessEntityStaffMembership, UserStoreAssignment
        from apps.organization.models import JobPosition, PersonnelPositionAssignment
        from apps.core import store_commerce

        position = JobPosition.objects.create(business_entity=self.business, code="order-clerk", title="Order clerk")
        staff = User.objects.create_user(username="orders-staff", email="orders@example.test", store=self.branch)
        member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.business, user=staff, created_by=self.owner, restricted_login=True)
        UserStoreAssignment.objects.create(user=staff, store=self.branch)
        PersonnelPositionAssignment.objects.create(membership=member, position=position)

        self.owner_login()
        url = reverse("organization:position_pages", args=[self.business.pk, position.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        row = next(row for row in response.context["payload"]["rows"] if row["key"] == store_commerce.PAGE.key)
        self.assertEqual(row["reason"], "")
        self.assertEqual({a["key"] for a in row["actions"] if a["available"]},
                         {store_commerce.VIEW.key, store_commerce.REVIEW.key})
        changes = {row["key"]: {row["key"]: "allow",
                   store_commerce.VIEW.key: "allow", store_commerce.REVIEW.key: "allow"}}
        self.assertEqual(self.client.post(url, {"snapshot": response.context["snapshot"],
            "changes": json.dumps(changes), "confirm": "yes"}).status_code, 302)
        self.assertTrue(position.page_grants.filter(page_id=row["key"], is_allowed=True).exists())
        self.assertEqual(position.capability_grants.filter(is_active=True).count(), 2)
        self.client.force_login(staff)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})
        home = self.client.get(reverse("stores:business_workspace_home"))
        self.assertContains(home, reverse("commerce:queue"))
        self.assertEqual(self.client.get(reverse("commerce:queue")).status_code, 200)
        rev = self.client.session[KEY]["revision"]
        self.assertEqual(self.client.post(reverse("commerce:configure"), {
            "workspace_revision": rev, "enabled": "on", "pickup": "on"}).status_code, 403)
        self.assertEqual(self.client.get(self.url("branding")).status_code, 403)
        self.owner_login()
        from apps.core import store_customers
        response = self.client.get(url)
        customer_page = next(row for row in response.context["payload"]["rows"] if row["key"] == store_customers.PAGE.key)
        changes = {customer_page["key"]: {customer_page["key"]: "allow", **{
            action["key"]: "allow" if action["key"] in {store_customers.VIEW.key, store_customers.UPDATE.key} else "deny"
            for action in customer_page["actions"] if action["available"]}}}
        self.assertEqual(self.client.post(url, {"snapshot": response.context["snapshot"],
            "changes": json.dumps(changes), "confirm": "yes"}).status_code, 302)
        self.client.force_login(staff)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})
        self.assertContains(self.client.get(reverse("customers:customer_list")), self.url("branding"))
        response = self.client.get(self.url("branding"))
        self.assertEqual(response.status_code, 200)
        from tempfile import TemporaryDirectory
        from io import BytesIO
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        with TemporaryDirectory() as root, self.settings_context(PRIVATE_CUSTOMER_UPLOAD_ROOT=root):
            buf = BytesIO()
            Image.new("RGB", (60, 60), "blue").save(buf, "PNG")
            self.assertEqual(self.client.post(self.url("branding"), {"workspace_revision": response.context["revision"],
                "version": response.context["version"], "operation": "upload",
                "image": SimpleUploadedFile("logo.png", buf.getvalue())}).status_code, 302)
            self.shop.refresh_from_db()
            self.assertTrue(self.shop.branding_key)
        self.assertEqual(self.client.get(self.url("credit_manage")).status_code, 403)
        self.buyer_login()
        self.add()
        self.submit(kind="order")
        order = OrderRequest.objects.get()
        rev = self.owner_login()
        seller_url = reverse("commerce:review", args=[order.reference])
        self.client.post(seller_url, {"workspace_revision": rev, "operation": "confirm", "expected": "submitted"})
        self.prepare_order(order, rev)
        self.client.post(seller_url, {"workspace_revision": rev, "operation": "ready", "expected": "confirmed"})
        self.client.force_login(staff)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})
        rev = self.client.session[KEY]["revision"]
        self.assertContains(self.client.get(reverse("commerce:detail", args=[order.reference])), "Cash on pickup")
        self.assertEqual(self.client.post(seller_url, {"workspace_revision": rev, "operation": "payment_collect",
            "expected": "ready", "expected_payment": "due", "received_amount": "100.00"}).status_code, 403)
        self.assertEqual(order.payment_arrangement.status, "due")

    @override_settings(ERP_UNIFIED_PERMISSIONS_ENABLED=True)
    def test_permission_editor_stays_locked_with_deactivated_registry(self):
        from apps.core.models import ResourceCapability
        from apps.organization.models import JobPosition
        position = JobPosition.objects.create(business_entity=self.business, code="order-clerk", title="Order clerk")
        self.owner_login()
        ResourceCapability.objects.filter(resource__module_id=COMMERCE, action__code="view").update(is_active=False)
        response = self.client.get(reverse("organization:position_pages", args=[self.business.pk, position.pk]))
        row = next(row for row in response.context["payload"]["rows"] if row["key"] == "commerce.requests")
        self.assertEqual(row["reason"], "Awaiting activation")
        self.assertFalse(any(a["available"] for a in row["actions"]))
        self.assertEqual(self.client.get(reverse("commerce:queue")).status_code, 403)

    def test_owner_launcher_reports_missing_setup_without_granting_access(self):
        from io import StringIO
        from django.core.management import call_command
        from apps.stores.models import Warehouse

        self.owner_login()
        home_url = reverse("stores:business_workspace_home")
        queue_url = reverse("commerce:queue")
        page = self.client.get(home_url)
        self.assertContains(page, queue_url)
        self.assertIn(queue_url, {card["href"] for card in page.context["launcher"]["available"]})
        out = StringIO()
        call_command("check_commerce", business=self.business.code, branch=self.branch.code, stdout=out)
        self.assertIn("Ready:", out.getvalue())

        Warehouse.objects.filter(store=self.branch).update(is_default=False)
        page = self.client.get(home_url)
        self.assertContains(page, "Configure an active default warehouse")
        self.assertNotIn(queue_url, {card["href"] for card in page.context["launcher"]["available"]})
        self.assertNotContains(page, 'href="' + queue_url + '"')
        self.assertEqual(self.client.get(queue_url).status_code, 403)
        out = StringIO()
        call_command("check_commerce", business=self.business.code, branch=self.branch.code, stdout=out)
        self.assertIn("default warehouse", out.getvalue())
        self.assertFalse(Warehouse.objects.filter(store=self.branch, is_default=True).exists())

    @override_settings(ERP_COMMERCE_ENABLED=False)
    def test_owner_launcher_reports_disabled_pilot(self):
        self.owner_login()
        page = self.client.get(reverse("stores:business_workspace_home"))
        self.assertContains(page, "Enable ERP_COMMERCE_ENABLED")
        self.assertNotContains(page, 'href="' + reverse("commerce:queue") + '"')

    def cart_mutation(self, operation, row=None, *, revision=None, **extra):
        data = {"operation": operation, "revision": str(revision or Cart.objects.get(buyer=self.buyer).revision), **extra}
        if operation not in {"select_all", "select_orderable"}:
            data["listing"] = (row or self.listing).pk
        return self.client.post(self.url("cart_change", self.shop.pk), data,
                                HTTP_ACCEPT="application/json", HTTP_X_CART_VIEW="1")

    def test_selected_only_submission_keeps_off_items_and_replay_is_safe(self):
        self.buyer_login()
        self.assertEqual(self.add(qty="2").status_code, 200)
        self.assertEqual(self.add(self.quote, qty="3").status_code, 200)
        cart = Cart.objects.get()
        token = cart.revision
        response = self.client.get(self.url("cart", self.shop.pk))
        self.assertContains(response, 'role="switch"')
        self.assertContains(response, "2 of 2 selected")
        self.assertContains(response, "To be quoted")
        self.assertEqual(response.context["selection"]["summaries"][0]["known_total"], Decimal("100"))
        self.assertTrue(response.context["selection"]["summaries"][1]["blocked"])

        result = self.cart_mutation("select", self.quote, selected="0").json()
        self.assertIn("1 of 2 selected", result["items_html"])
        self.assertIn("100.00", result["summary_html"])
        self.assertNotEqual(result["revision"], str(token))
        self.assertFalse(CartLine.objects.get(listing=self.quote).selected)
        self.assertEqual(self.cart_mutation("increment", revision=token).status_code, 400)
        self.assertEqual(self.cart_mutation("increment").status_code, 200)
        self.assertEqual(CartLine.objects.get(listing=self.listing).quantity, Decimal("3"))
        self.assertFalse(CartLine.objects.get(listing=self.quote).selected)
        response = self.client.get(self.url("cart", self.shop.pk))
        self.assertFalse(response.context["selection"]["summaries"][1]["blocked"])
        self.assertEqual(response.context["selection"]["summaries"][1]["known_total"], Decimal("150"))
        cart.refresh_from_db()
        token = cart.revision
        self.submit(token, kind="order")
        order = OrderRequest.objects.get()
        self.assertEqual(order.lines.count(), 1)
        self.assertEqual(order.lines.get().variant_id, self.listing.variant_id)
        self.assertEqual(order.lines.get().subtotal, Decimal("150"))
        self.assertEqual(CartLine.objects.count(), 1)
        self.assertEqual(CartLine.objects.get().listing_id, self.quote.pk)
        self.assertFalse(CartLine.objects.get().selected)
        self.submit(token, kind="order")
        self.assertEqual(OrderRequest.objects.count(), 1)
        self.submit()
        self.assertEqual(OrderRequest.objects.count(), 1)
        self.assertEqual(self.cart_mutation("select", self.quote, selected="1").status_code, 200)
        self.submit()
        self.assertEqual(OrderRequest.objects.count(), 2)
        self.assertFalse(CartLine.objects.exists())

    def test_select_all_and_unavailable_items(self):
        self.buyer_login()
        self.add()
        self.add(self.quote)
        self.assertEqual(self.cart_mutation("select_all", selected="0").status_code, 200)
        self.assertFalse(CartLine.objects.filter(selected=True).exists())
        self.submit()
        self.assertFalse(OrderRequest.objects.exists())
        self.assertEqual(self.cart_mutation("select_all", selected="anything").status_code, 400)
        self.quote.published = False
        self.quote.save(update_fields=["published"])
        self.assertEqual(self.cart_mutation("select", self.quote, selected="1").status_code, 400)
        self.assertEqual(self.cart_mutation("select_all", selected="1").status_code, 200)
        self.assertTrue(CartLine.objects.get(listing=self.listing).selected)
        self.assertFalse(CartLine.objects.get(listing=self.quote).selected)
        response = self.client.get(self.url("cart", self.shop.pk))
        self.assertTrue(response.context["selection"]["all_selected"])
        self.assertEqual(response.context["selection"]["selected_count"], 1)
        self.assertContains(response, "Unavailable item")
        self.submit()
        self.assertEqual(OrderRequest.objects.get().lines.count(), 1)
        self.assertTrue(CartLine.objects.filter(listing=self.quote, selected=False).exists())

    def test_decimal_quantity_stepper_and_trade_reference_totals(self):
        unit = self.listing.variant.product.unit_for_sale
        unit.allow_decimal = True
        unit.save(update_fields=["allow_decimal"])
        CustomerCreditPolicy.objects.create(customer=self.customer, classification="reseller",
                                           currency_symbol=self.branch.currency_symbol, updated_by=self.owner)
        self.buyer_login()
        self.assertEqual(self.add(qty="2.5").status_code, 200)
        self.assertEqual(self.cart_mutation("increment").status_code, 200)
        self.assertEqual(CartLine.objects.get().quantity, Decimal("3.5"))
        self.assertEqual(self.cart_mutation("decrement").status_code, 200)
        self.assertEqual(CartLine.objects.get().quantity, Decimal("2.5"))
        selection = self.client.get(self.url("cart", self.shop.pk)).context["selection"]
        self.assertEqual(selection["summaries"][0]["known_total"], Decimal("100"))
        self.assertEqual(selection["summaries"][1]["known_total"], Decimal("100"))
        self.assertEqual(self.cart_mutation("set", quantity="0.25").status_code, 200)
        self.assertEqual(self.cart_mutation("decrement").status_code, 400)
        self.assertEqual(CartLine.objects.get().quantity, Decimal("0.25"))
        self.submit()
        self.assertEqual(OrderRequest.objects.get().lines.get().subtotal, Decimal("10"))

    def test_selection_mutation_rejects_foreign_buyer_and_bad_inputs(self):
        self.buyer_login()
        self.add()
        revision = Cart.objects.get().revision
        self.assertEqual(self.cart_mutation("select", self.quote, selected="0").status_code, 400)
        self.assertEqual(self.cart_mutation("select", selected="2").status_code, 400)
        self.assertEqual(self.cart_mutation("set", quantity="1", selected="0").status_code, 400)
        self.assertEqual(self.client.post(self.url("cart_change", self.shop.pk), {
            "operation": "select_all", "selected": "0", "revision": str(revision), "listing": self.listing.pk},
            HTTP_ACCEPT="application/json").status_code, 404)
        self.client.force_login(self.stranger)
        self.assertEqual(self.cart_mutation("select_all", revision=revision, selected="0").status_code, 400)
        self.assertTrue(CartLine.objects.get().selected)


    def test_priced_checkout_agreement_is_required_and_price_changes_require_new_consent(self):
        self.buyer_login()
        self.add()
        response = self.client.get(self.url("cart", self.shop.pk))
        self.assertEqual(response.context["form"].initial["kind"], "order")
        self.assertContains(response, "I agree to the displayed product prices")
        old_token = response.context["form"].initial["price_token"]
        self.submit(kind="order", agree_price="")
        self.submit(kind="order", price_token="forged")
        self.assertFalse(OrderRequest.objects.exists())
        self.listing.variant.selling_price = Decimal("70")
        self.listing.variant.save(update_fields=["selling_price"])
        self.submit(kind="order", price_token=old_token)
        self.assertFalse(OrderRequest.objects.exists())
        self.assertEqual(CartLine.objects.count(), 1)
        response = self.client.get(self.url("cart", self.shop.pk))
        self.assertContains(response, "140.00")
        self.submit(kind="order", price_token=response.context["form"].initial["price_token"])
        order = OrderRequest.objects.get()
        self.assertIsNotNone(order.price_agreed_at)
        self.assertEqual(order.product_subtotal, Decimal("140"))
        self.assertEqual(order.lines.get().price_kind, "retail")

    def test_wholesale_order_requires_trade_eligibility_and_published_mode(self):
        self.buyer_login()
        self.listing.price_mode = "trade"
        self.listing.save(update_fields=["price_mode"])
        self.add()
        page = self.client.get(self.url("cart", self.shop.pk))
        self.assertTrue(page.context["selection"]["order_blocked"])
        self.assertNotContains(page, "40.00")
        self.submit(kind="order")
        self.assertFalse(OrderRequest.objects.exists())
        CustomerCreditPolicy.objects.create(customer=self.customer, classification="reseller",
                                           currency_symbol=self.branch.currency_symbol, updated_by=self.owner)
        page = self.client.get(self.url("cart", self.shop.pk))
        self.assertFalse(page.context["selection"]["order_blocked"])
        self.assertContains(page, "80.00")
        self.submit(kind="order")
        order = OrderRequest.objects.get()
        self.assertEqual(order.lines.get().reference_price, Decimal("40"))
        self.assertEqual(order.lines.get().price_kind, "trade")
        self.assertIsNotNone(order.price_agreed_at)

    def test_delivery_order_status_notifications_and_single_posting(self):
        from datetime import timedelta
        self.settings.delivery = True
        self.settings.save(update_fields=["delivery"])
        self.buyer_login()
        self.add()
        date = (timezone.localdate() + timedelta(days=2)).isoformat()
        self.submit(kind="order", method="delivery", address="Demo address")
        self.assertFalse(OrderRequest.objects.exists())
        self.submit(kind="order", method="delivery", requested_date=date)
        self.assertFalse(OrderRequest.objects.exists())
        self.submit(kind="order", method="delivery", address="Demo address", requested_date=date)
        order = OrderRequest.objects.get()
        self.assertEqual(order.status, "submitted")
        self.assertEqual(order.requested_date.isoformat(), date)
        self.assertEqual(OrderNotice.objects.filter(order=order).count(), 1)
        sale_count, movement_count = Sale.objects.count(), StockMovement.objects.count()
        seller_url = reverse("commerce:review", args=[order.reference])
        rev = self.owner_login()
        def action(operation, expected, **extra):
            return self.client.post(seller_url, {"workspace_revision": rev, "operation": operation,
                                                "expected": expected, **extra})
        action("complete", "submitted")
        action("review", "submitted")
        action("confirm", "review")
        order.refresh_from_db()
        self.assertEqual((order.status, order.preparation, order.payment_arrangement.status), ("confirmed", "queued", "due"))
        self.assertContains(self.client.get(reverse("commerce:preparation")), order.number)
        action("dispatch", "confirmed")
        self.assertEqual(OrderRequest.objects.get(pk=order.pk).status, "confirmed")
        self.prepare_order(order, rev)
        self.assertContains(self.client.get(reverse("commerce:delivery")), order.number)
        manage = reverse("commerce:delivery_manage", args=[order.reference])
        self.client.post(manage, {"workspace_revision": rev, "expected": "confirmed", "operation": "assign", "driver": self.owner.pk})
        response = self.client.post(reverse("commerce:delivery_handover", args=[order.reference]),
                                    {"workspace_revision": rev, "expected": "confirmed", "operation": "start_delivery"})
        self.assertRedirects(response, reverse("commerce:delivery") + "?tab=dispatched", fetch_redirect_response=False)
        order.refresh_from_db()
        self.assertEqual((order.status, order.driver_id, order.payment_arrangement.status), ("dispatched", self.owner.pk, "due"))
        self.assertIsNotNone(order.driver_started_at)
        action("payment_collect", "dispatched", expected_payment="due", received_amount="100.00", actual_receipt="on")
        self.assertEqual(OrderRequest.objects.get(pk=order.pk).payment_arrangement.status, "due")
        response = self.client.post(reverse("commerce:delivery_handover", args=[order.reference]), {"workspace_revision": rev, "note": "Received by customer", "proof": self.delivery_photo()})
        self.assertRedirects(response, reverse("commerce:delivery") + "?tab=delivered", fetch_redirect_response=False)
        order.refresh_from_db()
        self.assertIsNotNone(order.handed_over_at)
        self.assertEqual(order.payment_arrangement.status, "due")
        self.assertEqual(Sale.objects.count(), sale_count)
        action("complete", "dispatched")
        self.assertEqual(OrderRequest.objects.get(pk=order.pk).status, "dispatched")
        action("payment_collect", "dispatched", expected_payment="due", received_amount="100.00")
        self.assertEqual(OrderRequest.objects.get(pk=order.pk).payment_arrangement.status, "due")
        action("payment_collect", "dispatched", expected_payment="due", received_amount="100.00", actual_receipt="on")
        self.assertEqual(OrderRequest.objects.get(pk=order.pk).payment_arrangement.status, "due")
        from uuid import uuid4
        from apps.commerce.models import DriverCashCollection, DriverCashRemittance
        from apps.treasury.models import FundEntry
        fund_count = FundEntry.objects.count()
        handover = reverse("commerce:delivery_handover", args=[order.reference])
        report = {"workspace_revision": rev, "operation": "report_cash", "received_amount": "100.00",
                  "collection_reference": "DRIVER001", "actual_receipt": "on"}
        self.client.post(handover, {**report, "received_amount": "99.00"})
        self.assertFalse(DriverCashCollection.objects.exists())
        self.client.post(handover, {k: v for k, v in report.items() if k != "actual_receipt"})
        self.assertFalse(DriverCashCollection.objects.exists())
        self.client.post(handover, report)
        self.client.post(handover, report)
        collection = DriverCashCollection.objects.get(order=order)
        self.assertEqual(collection.amount, Decimal("100.00"))
        self.assertEqual(collection.outstanding, Decimal("100.00"))
        self.assertEqual(OrderRequest.objects.get(pk=order.pk).payment_arrangement.status, "due")
        self.assertEqual(Sale.objects.count(), sale_count)
        self.assertEqual(FundEntry.objects.count(), fund_count)
        self.assertContains(self.client.get(reverse("commerce:detail", args=[order.reference])), "Receive cash from driver")
        treasury = reverse("treasury:index") + "?tab=driver_cash"
        page = self.client.get(treasury)
        self.assertContains(page, order.number)
        self.assertEqual(page.context["driver_cash_summary"][0]["outstanding"], Decimal("100.00"))
        first = {"expected_payment": "due", "received_amount": "80.00", "actual_receipt": "on",
                 "collection_reference": "REMIT001", "remittance_key": str(uuid4())}
        action("payment_remit", "dispatched", **{**first, "received_amount": "101.00"})
        self.assertFalse(DriverCashRemittance.objects.exists())
        action("payment_remit", "dispatched", **first)
        action("payment_remit", "dispatched", **first)
        self.assertEqual(DriverCashRemittance.objects.count(), 1)
        self.assertEqual(collection.outstanding, Decimal("20.00"))
        self.assertEqual(OrderRequest.objects.get(pk=order.pk).payment_arrangement.status, "due")
        self.assertEqual(FundEntry.objects.count(), fund_count)
        summary = self.client.get(treasury).context["driver_cash_summary"][0]
        self.assertEqual((summary["outstanding"], summary["pending_pos"]), (Decimal("20.00"), Decimal("80.00")))
        self.buyer_login()
        detail = self.client.get(self.url("order_detail", order.reference))
        self.assertContains(detail, "Do not pay a second time")
        self.assertNotContains(detail, "REMIT001")
        rev = self.owner_login()
        action("payment_remit", "dispatched", expected_payment="due", received_amount="20.00",
               actual_receipt="on", collection_reference="REMIT002", remittance_key=str(uuid4()))
        self.assertEqual(collection.outstanding, Decimal("0.00"))
        self.assertEqual(OrderRequest.objects.get(pk=order.pk).payment_arrangement.status, "collected")
        self.assertEqual(Sale.objects.count(), sale_count)
        self.assertEqual(FundEntry.objects.count(), fund_count)
        action("complete", "dispatched")
        self.post_reserved_order(order, rev)
        self.client.post(seller_url, {"operation": "complete", "expected": "dispatched", "workspace_revision": rev})
        order.refresh_from_db()
        self.assertEqual(order.status, "completed")
        self.assertEqual(list(order.notices.order_by("pk").values_list("status", flat=True)),
                         ["submitted", "review", "confirmed", "preparing", "prepared", "dispatched", "delivered", "cod_reported", "payment_collected", "sale_posted", "completed"])
        self.assertEqual((Sale.objects.count(), StockMovement.objects.count()), (sale_count + 1, movement_count + 1))
        self.assertEqual(FundEntry.objects.count(), fund_count)
        page = self.client.get(treasury)
        self.assertEqual(page.context["driver_cash_summary"], [])
        self.assertContains(page, "Sale posted")
        self.buyer_login()
        page = self.client.get(self.url("notifications"))
        self.assertContains(page, "Completed")
        self.assertContains(page, order.number)
        self.assertEqual(page.context["buyer_unread_orders"](), 11)
        event = order.notices.get(status="completed")
        self.assertRedirects(self.client.post(self.url("open_notification", event.pk)),
                             self.url("order_detail", order.reference))
        event.refresh_from_db()
        self.assertIsNotNone(event.read_at)
        self.assertEqual(self.client.get(self.url("open_notification", event.pk)).status_code, 405)
        self.assertContains(self.client.get(self.url("order_detail", order.reference)), "Out for delivery")
        self.client.force_login(self.stranger)
        self.assertNotContains(self.client.get(self.url("notifications")), order.number)
        self.assertEqual(self.client.post(self.url("open_notification", event.pk)).status_code, 404)
        self.client.post(self.url("read_notifications"))
        self.assertEqual(order.notices.filter(read_at=None).count(), 10)
        self.buyer_login()
        self.client.post(self.url("read_notifications"))
        self.assertFalse(order.notices.filter(read_at=None).exists())

    def test_unpriced_rfq_cannot_be_confirmed_and_rejection_notifies_buyer(self):
        self.buyer_login()
        self.add(self.quote)
        self.submit(kind="rfq")
        order = OrderRequest.objects.get()
        rev = self.owner_login()
        url = reverse("commerce:review", args=[order.reference])
        self.client.post(url, {"operation": "confirm", "expected": "submitted", "workspace_revision": rev})
        order.refresh_from_db()
        self.assertEqual(order.status, "submitted")
        self.client.post(url, {"operation": "reject", "expected": "submitted", "workspace_revision": rev, "note": "Unavailable"})
        order.refresh_from_db()
        self.assertEqual(order.status, "rejected")
        self.assertTrue(order.notices.filter(status="rejected").exists())
        self.buyer_login()
        self.assertContains(self.client.get(self.url("notifications")), "Rejected")
        self.assertContains(self.client.get(self.url("order_detail", order.reference)), "Unavailable")


    def test_variant_picker_adds_exact_listing_and_snapshots_size_color(self):
        product = self.listing.variant.product
        self.listing.variant.size = "34"
        self.listing.variant.color = "Black"
        self.listing.variant.save(update_fields=["size", "color"])
        variant = ProductVariant.objects.create(product=product, name="36 White", size="36", color="White",
            sku="WHITE36", selling_price=Decimal("75"), wholesale_price=Decimal("65"))
        listing = CustomerCatalogListing.objects.create(storefront=self.shop, variant=variant, published=True, price_mode="both")
        StockLevel.objects.create(warehouse=self.branch.warehouses.get(is_default=True), variant=variant, quantity=1000)
        self.buyer_login()
        detail = self.client.get(self.url("catalog_product", self.shop.pk, product.pk))
        self.assertContains(detail, 'data-size="36"')
        self.assertContains(detail, 'data-color="White"')
        self.assertContains(detail, 'data-price="75.00"')
        self.assertContains(detail, "data-picker-plus")
        self.assertContains(detail, "data-picker-minus")
        self.assertTrue(detail.context["can_order"])
        self.assertEqual(self.add(listing, qty="20").status_code, 200)
        self.assertEqual(self.add(self.listing, qty="2").status_code, 200)
        self.assertEqual(CartLine.objects.filter(listing=listing, quantity=20).count(), 1)
        page = self.client.get(self.url("cart", self.shop.pk))
        self.assertContains(page, "Size: 36")
        self.assertContains(page, "Color: White")
        self.assertEqual(page.context["selection"]["summaries"][1]["known_total"], Decimal("1600"))
        token = page.context["form"].initial["price_token"]
        variant.color = "Ivory"
        variant.save(update_fields=["color"])
        self.submit(kind="order", price_token=token)
        self.assertFalse(OrderRequest.objects.exists())
        self.submit(kind="order")
        order = OrderRequest.objects.get()
        line = order.lines.get(variant=variant)
        self.assertEqual((line.size, line.color, line.quantity, line.reference_price), ("36", "Ivory", Decimal("20"), Decimal("75")))
        variant.size = "37"
        variant.color = "White"
        variant.save(update_fields=["size", "color"])
        self.assertContains(self.client.get(self.url("order_detail", order.reference)), "Color: Ivory")
        self.assertEqual(line.size, "36")

    def configure_drink(self):
        product = self.listing.variant.product
        product.name = "Americano"
        product.made_to_order = product.featured = True
        product.menu_groups = [
            {"name": "Size", "mode": "one", "choices": [
                {"name": "Small", "price": "0.00"}, {"name": "Medium", "price": "30.00"}, {"name": "Large", "price": "60.00"}]},
            {"name": "Sugar", "mode": "one", "choices": [
                {"name": "50%", "price": "0.00"}, {"name": "100%", "price": "0.00"}]},
            {"name": "Extras", "mode": "many", "choices": [{"name": "Espresso shot", "price": "25.00"}]},
        ]
        product.save()
        self.listing.variant.name = "Small"
        self.listing.variant.size = "Small"
        self.listing.variant.selling_price = Decimal("150")
        self.listing.variant.save()
        from apps.catalog.models import RecipeIngredient
        ingredient = Product.objects.create(business_entity=self.business, name="Coffee beans", category=product.category, base_unit=product.base_unit)
        supply = ProductVariant.objects.create(product=ingredient, sku="COFFEE-BEANS", is_default=True, cost_price=5, selling_price=10)
        RecipeIngredient.objects.create(product=product, variant=supply, quantity=1)
        StockLevel.objects.create(warehouse=self.branch.warehouses.get(is_default=True), variant=supply, quantity=100)
        from apps.catalog.menu import revision
        return product, revision(product.menu_groups)

    def test_online_menu_choices_group_cart_and_snapshot_options(self):
        product, version = self.configure_drink()
        duplicate = ProductVariant.objects.create(product=product, name="Large", sku="COFFEE-L",
                                                  selling_price=Decimal("210"))
        listing = CustomerCatalogListing.objects.create(storefront=self.shop, variant=duplicate, published=True, price_mode="retail")
        self.buyer_login()
        catalog = self.client.get(self.url("catalog", self.shop.pk))
        self.assertContains(catalog, "Customizable")
        page = self.client.get(self.url("catalog_product", self.shop.pk, product.pk))
        self.assertContains(page, "Espresso shot")
        self.assertContains(page, 'data-extra="25.00"')
        self.assertContains(page, 'name="menu_group_0"')
        self.assertEqual([v["id"] for v in page.context["variants"]], [self.listing.pk])
        self.assertEqual(self.add(listing, menu_revision=version, menu_choice=["0:0", "1:0"]).status_code, 404)
        self.assertEqual(self.add().status_code, 400)
        for choices in (["0:0"], ["0:0", "0:1", "1:0"], ["0:0", "1:0", "2:0", "2:0"], ["0:9", "1:0"]):
            self.assertEqual(self.add(menu_revision=version, menu_choice=choices).status_code, 400)
        self.assertEqual(self.add(menu_revision="stale", menu_choice=["0:0", "1:0"]).status_code, 400)
        self.assertFalse(CartLine.objects.exists())
        # Native form input groups; each configuration retains its own line and price.
        small = {"menu_revision": version, "menu_group_0": "0:0", "menu_group_1": "1:0"}
        large = {"menu_revision": version, "menu_group_0": "0:2", "menu_group_1": "1:1", "menu_group_2": "2:0"}
        self.assertEqual(self.add(qty="1", **small).status_code, 200)
        self.assertEqual(self.add(qty="2", **large).status_code, 200)
        self.assertEqual(self.add(qty="1", **small).status_code, 200)
        small_line, large_line = CartLine.objects.order_by("pk")
        self.assertEqual((small_line.quantity, large_line.quantity), (Decimal("2"), Decimal("2")))
        self.assertNotEqual(small_line.menu_key, large_line.menu_key)
        self.assertEqual(self.cart_mutation("increment").status_code, 400)  # ambiguous legacy listing
        cart = Cart.objects.get()
        result = self.client.post(self.url("cart_change", self.shop.pk), {
            "line": large_line.pk, "operation": "increment", "revision": str(cart.revision)},
            HTTP_ACCEPT="application/json", HTTP_X_CART_VIEW="1")
        self.assertEqual(result.status_code, 200)
        self.assertIn("Size: Large", result.json()["items_html"])
        self.assertIn("Espresso shot", result.json()["items_html"])
        page = self.client.get(self.url("cart", self.shop.pk))
        self.assertEqual(page.context["selection"]["summaries"][1]["known_total"], Decimal("1005"))
        self.assertEqual(self.submit(kind="order").status_code, 302)
        order = OrderRequest.objects.get()
        self.assertEqual(order.lines.count(), 2)
        self.assertEqual(order.product_subtotal, Decimal("1005"))
        line = order.lines.get(menu_key=large_line.menu_key)
        self.assertEqual(line.reference_price, Decimal("235"))
        self.assertIn("Size: Large · Sugar: 100% · Extras: Espresso shot", line.menu_label)
        self.assertEqual(line.size, "")
        product.menu_groups[0]["choices"][2]["name"] = "Extra Large"
        product.save(update_fields=["menu_groups"])
        detail = self.client.get(self.url("order_detail", order.reference))
        self.assertContains(detail, "Size: Large")
        self.assertNotContains(detail, "Extra Large")
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(StockMovement.objects.exists())

    def test_menu_price_visibility_and_stale_selections(self):
        product, version = self.configure_drink()
        self.listing.price_mode = "quote"
        self.listing.save(update_fields=["price_mode"])
        self.buyer_login()
        detail = self.client.get(self.url("catalog_product", self.shop.pk, product.pk))
        self.assertContains(detail, "Espresso shot")
        self.assertNotContains(detail, 'data-extra="25.00"')
        self.assertNotContains(detail, 'data-price="150.00"')
        self.assertEqual(self.add(menu_revision=version, menu_choice=["0:2", "1:1", "2:0"]).status_code, 200)
        page = self.client.get(self.url("cart", self.shop.pk))
        self.assertTrue(page.context["selection"]["order_blocked"])
        self.assertFalse(page.context["selection"]["rfq_blocked"])
        product.menu_groups[2]["choices"][0]["price"] = "35.00"
        product.save(update_fields=["menu_groups"])
        page = self.client.get(self.url("cart", self.shop.pk))
        self.assertContains(page, "Unavailable item")
        self.assertTrue(page.context["selection"]["rfq_blocked"])
        self.submit()
        self.assertFalse(OrderRequest.objects.exists())
        self.assertEqual(self.cart_mutation("remove").status_code, 200)
        from apps.catalog.menu import revision
        self.assertEqual(self.add(menu_revision=revision(product.menu_groups), menu_choice=["0:2", "1:1", "2:0"]).status_code, 200)
        self.submit()
        line = OrderRequest.objects.get().lines.get()
        self.assertIsNone(line.reference_price)
        self.assertIn("Espresso shot", line.menu_label)

    def test_wholesale_menu_and_listing_scope(self):
        product, version = self.configure_drink()
        CustomerCreditPolicy.objects.create(customer=self.customer, classification="reseller",
                                           currency_symbol=self.branch.currency_symbol, updated_by=self.owner)
        self.buyer_login()
        self.assertEqual(self.add(qty="1", menu_revision=version, menu_choice=["0:1", "1:0", "2:0"]).status_code, 200)
        page = self.client.get(self.url("cart", self.shop.pk))
        self.assertEqual(page.context["selection"]["summaries"][1]["known_total"], Decimal("95"))
        line = CartLine.objects.get()
        self.client.force_login(self.stranger)
        self.assertEqual(self.add(qty="1", menu_revision=version, menu_choice=["0:1", "1:0", "2:0"]).status_code, 200)
        stranger_cart = Cart.objects.get(buyer=self.stranger)
        page = self.client.get(self.url("cart", self.shop.pk))
        self.assertEqual(page.context["selection"]["summaries"][1]["known_total"], Decimal("205"))
        response = self.client.post(self.url("cart_change", self.shop.pk), {
            "line": line.pk, "operation": "remove", "revision": str(stranger_cart.revision)}, HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(CartLine.objects.filter(pk=line.pk).exists())

    @override_settings(ERP_CUSTOMER_CREDIT_POLICY_ENABLED=True, ERP_OBLIGATIONS_ENABLED=True)
    def test_documented_credit_application_and_owner_review(self):
        from tempfile import TemporaryDirectory
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.customers.models import CreditApplication
        from apps.obligations.models import Receivable
        with TemporaryDirectory() as root, self.settings_context(PRIVATE_CUSTOMER_UPLOAD_ROOT=root):
            rev = self.owner_login()
            self.assertEqual(self.client.post(self.url("credit_manage"), {"workspace_revision": rev,
                "enabled": "on", "offer": "Apply for 30-day terms"}).status_code, 302)
            self.client.force_login(self.stranger)
            self.assertContains(self.client.get(self.url("catalog", self.shop.pk)), "Apply for credit")
            url = self.url("credit_apply", self.shop.pk)
            data = {"name": "New buyer", "requested_limit": "10000", "requested_terms": "30", "purpose": "Stock replenishment"}
            self.assertEqual(self.client.post(url, data).status_code, 200)
            self.assertFalse(CreditApplication.objects.exists())
            self.assertEqual(self.client.post(url, {**data, "document": SimpleUploadedFile("bad.jpg", b"invalid")}).status_code, 200)
            self.assertFalse(CreditApplication.objects.exists())
            evidence = b"%PDF-1.4\nsynthetic evidence\n%%EOF"
            self.assertEqual(self.client.post(url, {**data, "document": SimpleUploadedFile("support.pdf", evidence)}).status_code, 302)
            app = CreditApplication.objects.get()
            self.assertEqual(app.status, "pending")
            self.assertFalse(CustomerCreditPolicy.objects.exists())
            self.assertFalse(CustomerRelationship.objects.filter(profile__user=self.stranger).exists())
            document = self.url("credit_document", app.pk)
            self.assertEqual(self.client.get(document).status_code, 403)
            self.assertContains(self.client.get(self.url("credit_history")), "Under review")
            self.buyer_login()
            self.assertNotContains(self.client.get(self.url("credit_history")), "10,000")
            self.assertEqual(self.client.get(document).status_code, 403)
            rev = self.owner_login()
            response = self.client.get(document)
            self.assertEqual(response.status_code, 200)
            self.assertIn("attachment", response["Content-Disposition"])
            self.assertEqual(b"".join(response.streaming_content), evidence)
            endpoint = self.url("credit_review", app.pk)
            payload = {"workspace_revision": rev, "operation": "approve", "approved_limit": "5000",
                       "approved_terms": "15", "note": "Documents reviewed"}
            self.assertEqual(self.client.post(endpoint, {**payload, "workspace_revision": "stale"}).status_code, 403)
            self.assertEqual(self.client.post(endpoint, payload).status_code, 302)
            app.refresh_from_db()
            self.assertEqual(app.status, "approved")
            policy = CustomerCreditPolicy.objects.get(customer=app.customer)
            self.assertTrue(policy.credit_enabled)
            self.assertEqual((policy.credit_limit, policy.payment_terms_days), (Decimal("5000"), 15))
            self.assertEqual(policy.classification, "individual")
            self.assertTrue(CustomerRelationship.objects.filter(profile__user=self.stranger, customer=app.customer,
                                                                 status="approved").exists())
            self.assertFalse(Receivable.objects.exists())
            self.assertEqual(self.client.post(endpoint, payload).status_code, 302)
            self.assertEqual(CustomerCreditPolicy.objects.count(), 1)
            self.client.force_login(self.stranger)
            self.assertContains(self.client.get(self.url("credit_history")), "5,000")

    def settings_context(self, **kwargs):
        from django.test import override_settings
        return override_settings(**kwargs)

    def test_storefront_branding_private_upload_and_discovery(self):
        from tempfile import TemporaryDirectory
        from io import BytesIO
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        with TemporaryDirectory() as root, self.settings_context(PRIVATE_CUSTOMER_UPLOAD_ROOT=root):
            self.client.force_login(self.stranger)
            self.assertContains(self.client.get(self.url("home")), self.shop.display_name)
            self.assertEqual(self.client.get(self.url("branding")).status_code, 403)
            rev = self.owner_login()
            endpoint = self.url("branding")
            version = self.client.get(endpoint).context["version"]
            buf = BytesIO()
            Image.new("RGB", (140, 90), "green").save(buf, "PNG")
            self.assertEqual(self.client.post(endpoint, {"workspace_revision": rev, "version": version,
                "operation": "upload", "image": SimpleUploadedFile("logo.png", buf.getvalue())}).status_code, 302)
            self.shop.refresh_from_db()
            self.assertTrue(self.shop.branding_key)
            self.assertEqual(self.client.get(self.url("branding_preview")).status_code, 200)
            self.client.force_login(self.stranger)
            url = self.url("branding_image", self.shop.pk)
            self.assertContains(self.client.get(self.url("home")), url)
            self.assertContains(self.client.get(self.url("catalog", self.shop.pk)), url)
            self.assertEqual(self.client.get(url)["Content-Type"], "image/webp")
            self.shop.published = False
            self.shop.save()
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_payment_configuration_and_fulfillment_choices(self):
        from .models import PaymentArrangement
        rev = self.owner_login()
        configure = reverse("commerce:configure")
        payload = {"workspace_revision": rev, "section": "payments", "pay_cash_pickup": "on",
                   "pay_cod": "on", "pay_gcash": "on", "pay_card_pickup": "on", "pay_customer_credit": "on"}
        self.client.post(configure, payload)
        self.settings.refresh_from_db()
        self.assertNotIn("gcash", self.settings.payment_channels)
        self.client.post(configure, {**payload, "instructions_gcash": "Demo receiving account"})
        self.settings.refresh_from_db()
        self.assertIn("gcash", self.settings.payment_channels)
        self.assertEqual(self.settings.payment_channels["gcash"], "Demo receiving account")
        self.client.post(configure, {"workspace_revision": rev, "enabled": "on", "pickup": "on", "delivery": "on"})
        self.settings.refresh_from_db()
        self.assertIn("gcash", self.settings.payment_channels)
        self.buyer_login()
        self.add()
        cart = self.client.get(self.url("cart", self.shop.pk))
        self.assertContains(cart, "GCash")
        self.assertContains(cart, "Cash on delivery")
        self.assertNotContains(cart, "Demo receiving account")
        self.assertNotContains(cart, 'value="customer_credit"')
        self.submit(kind="order", payment_method="cod")
        self.assertFalse(OrderRequest.objects.exists())
        self.submit(kind="order", payment_method="customer_credit")
        self.assertFalse(OrderRequest.objects.exists())
        self.submit(kind="order", payment_method="card_pickup")
        row = PaymentArrangement.objects.get()
        self.assertEqual((row.method, row.amount, row.status), ("card_pickup", Decimal("100"), "confirmation"))
        self.assertContains(self.client.get(self.url("order_detail", row.order.reference)), "Wait for seller confirmation")

    def test_digital_proof_verification_and_release(self):
        from io import BytesIO
        from tempfile import TemporaryDirectory
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        from .models import PaymentArrangement, TransferProof
        self.settings.payment_channels = {"gcash": "Demo receiving account"}
        self.settings.save(update_fields=["payment_channels"])
        def proof():
            stream = BytesIO()
            Image.new("RGB", (40, 40), "blue").save(stream, format="PNG")
            return SimpleUploadedFile("sample.png", stream.getvalue(), content_type="image/png")
        self.buyer_login()
        self.add()
        self.submit(kind="order", payment_method="gcash")
        order = OrderRequest.objects.get()
        endpoint = self.url("order_payment_proof", order.reference)
        detail = self.url("order_detail", order.reference)
        with TemporaryDirectory() as root, self.settings_override_uploads(root):
            self.client.post(endpoint, {"transfer_reference": "DEMO123", "proof": proof()})
            self.assertFalse(TransferProof.objects.exists())
            self.assertNotContains(self.client.get(detail), "Demo receiving account")
            rev = self.owner_login()
            seller = reverse("commerce:review", args=[order.reference])
            def action(operation, expected="confirmed", **extra):
                return self.client.post(seller, {"workspace_revision": rev, "operation": operation, "expected": expected, **extra})
            action("confirm", "submitted")
            order.refresh_from_db()
            self.assertEqual(order.status, "confirmed")
            action("ready")
            order.refresh_from_db()
            self.assertEqual(order.status, "confirmed")
            self.buyer_login()
            self.assertContains(self.client.get(detail), "Demo receiving account")
            self.client.post(endpoint, {"transfer_reference": "DEMO123", "proof": SimpleUploadedFile("bad.png", b"not image")})
            self.assertFalse(TransferProof.objects.exists())
            self.client.force_login(self.stranger)
            self.assertEqual(self.client.post(endpoint, {"transfer_reference": "DEMO123", "proof": proof()}).status_code, 404)
            self.buyer_login()
            self.client.post(endpoint, {"transfer_reference": "demo 123", "proof": proof()})
            attempt = TransferProof.objects.get()
            row = PaymentArrangement.objects.get()
            self.assertEqual((attempt.status, attempt.reference, row.status), ("review", "DEMO123", "proof_review"))
            self.assertNotContains(self.client.get(detail), "Demo receiving account")
            self.client.post(endpoint, {"transfer_reference": "DUPLICATE", "proof": proof()})
            self.assertEqual(TransferProof.objects.count(), 1)
            rev = self.owner_login()
            self.assertContains(self.client.get(reverse("commerce:detail", args=[order.reference])), "Verify actual receipt")
            download = self.client.get(reverse("commerce:detail", args=[order.reference]) + "?proof=" + str(attempt.pk))
            self.assertEqual(download.status_code, 200)
            self.assertTrue(b"".join(download.streaming_content))
            action("payment_verify", expected_payment="proof_review", attempt=attempt.pk, received_amount="99")
            row.refresh_from_db()
            self.assertEqual(row.status, "proof_review")
            action("payment_decline", expected_payment="proof_review", attempt=attempt.pk, note="Reference not found")
            row.refresh_from_db()
            self.assertEqual(row.status, "declined")
            self.buyer_login()
            self.assertContains(self.client.get(detail), "Reference not found")
            self.client.post(endpoint, {"transfer_reference": "DEMO456", "proof": proof()})
            rev = self.owner_login()
            attempt = TransferProof.objects.get(reference="DEMO456")
            action("payment_verify", expected_payment="proof_review", attempt=attempt.pk, received_amount="100.00")
            row.refresh_from_db()
            self.assertEqual(row.status, "verified")
            action("cancel", note="No refund flow")
            order.refresh_from_db()
            self.assertEqual(order.status, "confirmed")
            self.prepare_order(order, rev)
            action("ready")
            action("complete", "ready")
            order.refresh_from_db()
            self.assertEqual(order.status, "ready")
            with override_settings(PRIVATE_PAYMENT_PROOF_ROOT=root):
                self.post_reserved_order(order, rev)
            action("handover", "ready")
            action("complete", "ready")
            order.refresh_from_db()
            self.assertEqual(order.status, "completed")
            self.assertEqual(order.notices.filter(status="payment_review").count(), 2)
            self.assertEqual(order.notices.filter(status="payment_verified").count(), 1)
            self.buyer_login()
            self.assertContains(self.client.get(self.url("notifications")), "Transfer verified")
            self.add()
            self.submit(kind="order", payment_method="gcash")
            second = OrderRequest.objects.exclude(pk=order.pk).get()
            rev = self.owner_login()
            self.client.post(reverse("commerce:review", args=[second.reference]), {"workspace_revision": rev, "operation": "confirm", "expected": "submitted"})
            self.buyer_login()
            self.client.post(self.url("order_payment_proof", second.reference), {"transfer_reference": "demo 456", "proof": proof()})
            self.assertEqual(TransferProof.objects.count(), 2)

    def settings_override_uploads(self, root):
        return override_settings(PRIVATE_CUSTOMER_UPLOAD_ROOT=root)

    @override_settings(ERP_OBLIGATIONS_ENABLED=True, ERP_CUSTOMER_CREDIT_POLICY_ENABLED=True, ERP_POS_CREDIT_ENABLED=True)
    def test_credit_checkout_posts_single_receivable(self):
        from .models import PaymentArrangement
        from apps.obligations.models import Receivable
        self.settings.payment_channels = {"cash_pickup": "", "customer_credit": ""}
        self.settings.save(update_fields=["payment_channels"])
        CustomerCreditPolicy.objects.create(customer=self.customer, credit_enabled=True, credit_limit=150,
            payment_terms_days=30, currency_symbol=self.branch.currency_symbol, updated_by=self.owner)
        self.buyer_login()
        self.add()
        self.assertContains(self.client.get(self.url("cart", self.shop.pk)), 'value="customer_credit"')
        self.submit(kind="order", payment_method="customer_credit")
        order = OrderRequest.objects.get()
        row = PaymentArrangement.objects.get()
        self.add()
        self.submit(kind="order", payment_method="customer_credit")
        self.assertEqual(OrderRequest.objects.count(), 1)
        rev = self.owner_login()
        seller = reverse("commerce:review", args=[order.reference])
        self.client.post(seller, {"workspace_revision": rev, "operation": "confirm", "expected": "submitted"})
        row.refresh_from_db()
        self.assertEqual(row.status, "credit_pending")
        self.client.post(seller, {"workspace_revision": rev, "operation": "ready", "expected": "confirmed"})
        order.refresh_from_db()
        self.assertEqual(order.status, "confirmed")
        self.prepare_order(order, rev)
        sale = self.post_reserved_order(order, rev, credit_due_on="approved_terms")
        row.refresh_from_db()
        self.assertEqual((row.status, row.credit_receivable_id), ("credit_linked", sale.credit_receivable.pk))
        self.assertEqual(Receivable.objects.count(), 1)
        self.client.post(seller, {"workspace_revision": rev, "operation": "ready", "expected": "confirmed"})
        order.refresh_from_db()
        self.assertEqual(order.status, "ready")


    def test_online_stock_limit_reservation_and_cancellation(self):
        from apps.inventory.services import available_for_sale
        warehouse = self.branch.warehouses.get(is_default=True)
        StockLevel.objects.filter(warehouse=warehouse, variant=self.listing.variant).update(quantity=10)
        self.buyer_login()
        page = self.client.get(self.url("catalog_product", self.shop.pk, self.listing.variant.product_id))
        self.assertContains(page, 'data-available="10"')
        self.assertEqual(self.add(qty="11").status_code, 400)
        self.assertEqual(self.add(qty="7").status_code, 200)
        self.assertEqual(self.add(qty="4").status_code, 400)
        self.submit(kind="order")
        order = OrderRequest.objects.get()
        self.assertEqual(available_for_sale(self.listing.variant, warehouse), 3)
        self.client.force_login(self.stranger)
        self.assertEqual(self.add(qty="4").status_code, 400)
        self.assertEqual(self.add(qty="3").status_code, 200)
        self.buyer_login()
        self.client.post(self.url("order_cancel", order.reference), {"expected": "submitted"})
        self.assertEqual(available_for_sale(self.listing.variant, warehouse), 10)

    def test_checkout_rechecks_stock_and_expired_reservations(self):
        from datetime import timedelta
        from apps.inventory.services import available_for_sale
        warehouse = self.branch.warehouses.get(is_default=True)
        StockLevel.objects.filter(warehouse=warehouse, variant=self.listing.variant).update(quantity=10)
        self.buyer_login()
        self.assertEqual(self.add(qty="7").status_code, 200)
        StockLevel.objects.filter(warehouse=warehouse, variant=self.listing.variant).update(quantity=6)
        self.submit(kind="order")
        self.assertFalse(OrderRequest.objects.exists())
        self.assertTrue(CartLine.objects.exists())
        StockLevel.objects.filter(warehouse=warehouse, variant=self.listing.variant).update(quantity=10)
        self.submit(kind="order")
        order = OrderRequest.objects.get()
        StockReservation.objects.filter(reference_type="online_order").update(expires_at=timezone.now()-timedelta(minutes=1))
        self.assertEqual(available_for_sale(self.listing.variant, warehouse), 10)
        StockLevel.objects.filter(warehouse=warehouse, variant=self.listing.variant).update(quantity=6)
        rev = self.owner_login()
        self.client.post(reverse("commerce:review", args=[order.reference]), {"operation":"confirm","expected":"submitted","workspace_revision":rev})
        order.refresh_from_db()
        self.assertEqual(order.status, "submitted")

    def test_cafe_options_share_ingredient_capacity(self):
        product, version = self.configure_drink()
        ingredient = product.recipe.get().variant
        StockLevel.objects.filter(variant=ingredient).update(quantity=5)
        self.buyer_login()
        endpoint = self.url("catalog_product", self.shop.pk, product.pk)
        query = {"availability": "1", "listing": self.listing.pk, "menu_revision": version, "menu_choice": ["0:0", "1:0"]}
        self.assertEqual(self.client.get(endpoint, query).json()["available"], "5")
        self.assertEqual(self.add(qty="4", menu_revision=version, menu_choice=["0:0", "1:0"]).status_code, 200)
        query["menu_choice"] = ["0:2", "1:1"]
        self.assertEqual(self.client.get(endpoint, query).json()["available"], "1")
        self.assertEqual(self.add(qty="2", menu_revision=version, menu_choice=["0:2", "1:1"]).status_code, 400)
        self.assertEqual(self.add(qty="1", menu_revision=version, menu_choice=["0:2", "1:1"]).status_code, 200)
        self.submit(kind="order")
        self.assertEqual(StockReservation.active().get(reference_type="online_order", variant=ingredient).quantity, 5)

    def test_pos_cannot_oversell_online_reserved_stock(self):
        from apps.sales import recipes, services as pos_services
        from apps.inventory.services import InsufficientStock
        warehouse = self.branch.warehouses.get(is_default=True)
        StockLevel.objects.filter(warehouse=warehouse, variant=self.listing.variant).update(quantity=10)
        self.buyer_login()
        self.assertEqual(self.add(qty="8").status_code, 200)
        self.submit(kind="order")
        self.branch.allow_negative_stock = True
        self.branch.save(update_fields=["allow_negative_stock"])
        lines, _ = pos_services.prepare_lines(self.branch, [{"variant": self.listing.variant, "quantity": 3}], "retail", "", 0)
        with self.assertRaises(InsufficientStock):
            recipes.plan_stock(lines, warehouse, self.branch)


    @override_settings(ERP_OBLIGATIONS_ENABLED=True, ERP_CUSTOMER_CREDIT_POLICY_ENABLED=True)
    def test_blocked_checkout_can_keep_orderable_lines_and_submit_credit(self):
        from datetime import timedelta
        from .models import PaymentArrangement
        self.settings.delivery = True
        self.settings.payment_channels = {"cod": "", "customer_credit": ""}
        self.settings.save(update_fields=["delivery", "payment_channels"])
        CustomerCreditPolicy.objects.create(customer=self.customer, credit_enabled=True, credit_limit=1000,
            payment_terms_days=30, currency_symbol=self.branch.currency_symbol, updated_by=self.owner)
        self.buyer_login()
        self.add()
        self.add(self.quote)
        page = self.client.get(self.url("cart", self.shop.pk))
        self.assertContains(page, "Wholesale sack")
        self.assertContains(page, "Price on request. Choose quotation or switch off this item.")
        self.assertContains(page, "Keep 1 orderable selected item")
        self.assertContains(page, "Request a quotation instead")
        old_revision = Cart.objects.get().revision
        date = (timezone.localdate() + timedelta(days=2)).isoformat()
        details = {"method": "delivery", "requested_date": date, "address": "Test address",
                   "contact": "Test contact", "note": "Leave at the counter", "payment_method": "customer_credit"}
        self.submit(kind="order", **details)
        self.assertFalse(OrderRequest.objects.exists())
        self.assertFalse(StockReservation.objects.exists())
        page = self.client.get(self.url("cart", self.shop.pk))
        self.assertContains(page, 'id="cart-retry-error"')
        for field, value in details.items():
            self.assertEqual(page.context["form"].initial[field], value)
        self.assertFalse(page.context["form"].initial["agree_price"])
        self.assertContains(page, 'value="customer_credit" checked')
        result = self.cart_mutation("select_orderable")
        self.assertEqual(result.status_code, 200, result.content)
        self.assertIn('data-cart-blocked="false"', result.json()["summary_html"])
        self.assertNotIn("Before placing your order", result.json()["status_html"])
        self.assertFalse(CartLine.objects.get(listing=self.quote).selected)
        self.assertEqual(self.cart_mutation("select_orderable", revision=old_revision).status_code, 400)
        self.submit(kind="order", **details)
        self.assertEqual(PaymentArrangement.objects.get().method, "customer_credit")
        self.assertTrue(CartLine.objects.filter(listing=self.quote, selected=False).exists())

    def test_named_stock_blockers_and_shared_cafe_selection(self):
        product, version = self.configure_drink()
        ingredient = product.recipe.get().variant
        self.buyer_login()
        self.assertEqual(self.add(qty="4", menu_revision=version, menu_choice=["0:0", "1:0"]).status_code, 200)
        self.assertEqual(self.add(qty="4", menu_revision=version, menu_choice=["0:2", "1:1"]).status_code, 200)
        StockLevel.objects.filter(variant=ingredient).update(quantity=5)
        page = self.client.get(self.url("cart", self.shop.pk))
        self.assertContains(page, "Requested 4 pc; only 1 available.")
        self.assertEqual(page.context["selection"]["orderable_count"], 1)
        lines = list(CartLine.objects.order_by("pk"))
        self.assertEqual(self.cart_mutation("select_orderable").status_code, 200)
        self.assertEqual(list(CartLine.objects.filter(selected=True).values_list("pk", flat=True)), [lines[0].pk])
        # The second configuration remains intact, switched off.
        self.assertEqual(CartLine.objects.get(pk=lines[1].pk).quantity, 4)
        self.submit(kind="order")
        self.assertEqual(StockReservation.active().get(reference_type="online_order").quantity, 4)

    @override_settings(ERP_OBLIGATIONS_ENABLED=True, ERP_CUSTOMER_CREDIT_POLICY_ENABLED=True)
    def test_credit_rejection_preserves_checkout_and_allows_corrected_payment(self):
        from .models import PaymentArrangement
        self.settings.payment_channels = {"cash_pickup": "", "customer_credit": ""}
        self.settings.save(update_fields=["payment_channels"])
        CustomerCreditPolicy.objects.create(customer=self.customer, credit_enabled=True, credit_limit=50,
            payment_terms_days=30, currency_symbol=self.branch.currency_symbol, updated_by=self.owner)
        self.buyer_login()
        self.add()
        self.submit(kind="order", payment_method="customer_credit", note="Please prepare for pickup")
        self.assertFalse(OrderRequest.objects.exists())
        self.assertFalse(StockReservation.objects.exists())
        page = self.client.get(self.url("cart", self.shop.pk))
        self.assertContains(page, "exceeds the customer&#x27;s available credit")
        self.assertEqual(page.context["form"].initial["note"], "Please prepare for pickup")
        self.assertEqual(page.context["initial_payment"], "customer_credit")
        self.assertFalse(page.context["form"].initial["agree_price"])
        self.submit(kind="order", payment_method="cash_pickup", note="Please prepare for pickup")
        self.assertEqual(PaymentArrangement.objects.get().method, "cash_pickup")

    def test_tax_exclusive_order_reports_quotation_requirement(self):
        self.branch.prices_include_tax = False
        self.branch.save(update_fields=["prices_include_tax"])
        self.buyer_login()
        self.add()
        page = self.client.get(self.url("cart", self.shop.pk))
        self.assertTrue(page.context["selection"]["order_blocked"])
        self.assertFalse(page.context["selection"]["rfq_blocked"])
        self.assertContains(page, "Tax-inclusive price must be confirmed by the seller.")
        self.assertContains(page, "Request a quotation instead")
        self.submit(kind="order")
        self.assertFalse(OrderRequest.objects.exists())
        self.submit(kind="rfq")
        self.assertEqual(OrderRequest.objects.get().kind, "rfq")

    def test_cafe_cash_pickup_preparation_and_handover_without_duplicate_ticket(self):
        from apps.sales.models import KitchenTicket
        product, version = self.configure_drink()
        self.buyer_login()
        self.add(menu_revision=version, menu_choice=["0:0", "1:0"])
        self.submit(kind="order")
        order = OrderRequest.objects.get()
        rev = self.owner_login()
        endpoint = reverse("commerce:review", args=[order.reference])
        def action(operation, expected, **extra):
            return self.client.post(endpoint, {"workspace_revision": rev, "operation": operation,
                                               "expected": expected, **extra})
        action("confirm", "submitted")
        self.prepare_order(order, rev)
        self.assertEqual(order.payment_arrangement.status, "due")
        self.assertEqual(KitchenTicket.objects.count(), 0)
        action("ready", "confirmed")
        order.refresh_from_db()
        self.assertEqual(order.status, "ready")
        action("handover", "ready")
        order.refresh_from_db()
        self.assertIsNotNone(order.handed_over_at)
        self.assertEqual(order.payment_arrangement.status, "due")
        self.assertEqual(Sale.objects.count(), 0)
        action("complete", "ready")
        self.assertEqual(OrderRequest.objects.get(pk=order.pk).status, "ready")
        action("payment_collect", "ready", expected_payment="due", received_amount=str(order.payment_arrangement.amount), actual_receipt="on")
        self.assertEqual(OrderRequest.objects.get(pk=order.pk).payment_arrangement.status, "collected")
        self.post_reserved_order(order, rev)
        action("complete", "ready")
        self.assertEqual(OrderRequest.objects.get(pk=order.pk).status, "completed")
        self.assertEqual(KitchenTicket.objects.count(), 0)

    def test_delivery_addon_not_required_for_manual_delivery(self):
        from datetime import timedelta
        self.plan.modules.remove("aes.commerce.delivery")
        self.settings.delivery = True
        self.settings.save(update_fields=["delivery"])
        self.buyer_login()
        self.add()
        self.submit(kind="order", method="delivery", address="Demo address",
                    requested_date=(timezone.localdate() + timedelta(days=1)).isoformat())
        order = OrderRequest.objects.get()
        rev = self.owner_login()
        self.assertEqual(self.client.get(reverse("commerce:delivery")).status_code, 403)
        endpoint = reverse("commerce:review", args=[order.reference])
        self.client.post(endpoint, {"workspace_revision": rev, "operation": "confirm", "expected": "submitted"})
        self.prepare_order(order, rev)
        self.client.post(endpoint, {"workspace_revision": rev, "operation": "dispatch", "expected": "confirmed"})
        order.refresh_from_db()
        self.assertEqual((order.status, order.payment_arrangement.status), ("dispatched", "due"))
        self.client.post(endpoint, {"workspace_revision": rev, "operation": "handover", "expected": "dispatched"})
        order.refresh_from_db()
        self.assertIsNotNone(order.handed_over_at)
        self.assertEqual(order.payment_arrangement.status, "due")

    @override_settings(ERP_UNIFIED_PERMISSIONS_ENABLED=True)
    def test_driver_only_sees_assigned_order_and_cannot_record_payment(self):
        from datetime import timedelta
        from apps.accounts.models import BusinessEntityStaffMembership, UserStoreAssignment
        from apps.organization.models import JobPosition, PersonnelPositionAssignment, JobPositionPageAccess, JobPositionCapability
        from apps.core.models import ResourceCapability
        position = JobPosition.objects.create(business_entity=self.business, code="driver", title="Driver")
        driver = User.objects.create_user(username="driver", email="driver@example.test", store=self.branch)
        member = BusinessEntityStaffMembership.objects.create(business_entity=self.business, user=driver,
                                                            created_by=self.owner, restricted_login=True)
        UserStoreAssignment.objects.create(user=driver, store=self.branch)
        PersonnelPositionAssignment.objects.create(membership=member, position=position)
        JobPositionPageAccess.objects.create(position=position, page_id="commerce.delivery", is_allowed=True)
        for cap in ResourceCapability.objects.filter(resource__module_id="aes.commerce.delivery",
                resource__code="deliveries", action__code__in=["view", "deliver"]):
            JobPositionCapability.objects.create(position=position, capability=cap)
        self.settings.delivery = True
        self.settings.delivery_origin = {"lat": "14.580000", "lng": "121.050000"}
        self.settings.save(update_fields=["delivery", "delivery_origin"])
        self.buyer_login()
        date = (timezone.localdate() + timedelta(days=1)).isoformat()
        for address in ("Assigned Demo address", "Unassigned Demo address"):
            self.add()
            self.submit(kind="order", method="delivery", address=address, requested_date=date,
                        delivery_latitude="14.590000", delivery_longitude="121.060000")
        assigned, other = [OrderRequest.objects.get(address=address) for address in ("Assigned Demo address", "Unassigned Demo address")]
        rev = self.owner_login()
        for order in (assigned, other):
            self.client.post(reverse("commerce:review", args=[order.reference]),
                {"workspace_revision": rev, "operation": "confirm", "expected": "submitted"})
            self.prepare_order(order, rev)
        manage = reverse("commerce:delivery_manage", args=[assigned.reference])
        self.client.post(manage, {"workspace_revision": rev, "expected": "confirmed", "operation": "assign", "driver": driver.pk})
        self.client.post(manage, {"workspace_revision": rev, "expected": "confirmed", "operation": "dispatch"})
        endpoint = reverse("commerce:delivery_handover", args=[assigned.reference])
        self.assertEqual(self.client.post(endpoint, {"workspace_revision": rev, "operation": "start_delivery",
                                                    "expected": "confirmed"}).status_code, 403)
        assigned.refresh_from_db()
        self.assertEqual((assigned.driver_id, assigned.status, assigned.driver_started_at), (driver.pk, "confirmed", None))
        self.assertContains(self.client.get(reverse("commerce:delivery"), {"tab": "prepared"}),
                            "Waiting for assigned driver to start")
        self.client.force_login(driver)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})
        rev = self.client.session[KEY]["revision"]
        self.assertContains(self.client.get(reverse("commerce:delivery")), "Accept &amp; start delivery")
        ready = self.client.get(reverse("commerce:delivery"), {"slip": assigned.reference})
        self.assertContains(ready, "Delivery slip")
        self.assertContains(ready, assigned.number)
        self.assertContains(ready, "Cash to collect on delivery")
        self.assertNotContains(ready, other.number)
        self.assertEqual(self.client.get(reverse("commerce:delivery"), {"slip": other.reference}).status_code, 404)
        self.assertEqual(self.client.get(reverse("commerce:delivery"), {"acknowledgment": assigned.reference}).status_code, 404)
        self.assertEqual(self.client.get(reverse("commerce:delivery"), {"slip": assigned.reference, "proof": assigned.reference}).status_code, 404)
        self.assertFalse(Sale.objects.exists())
        start_data = {"workspace_revision": rev, "operation": "start_delivery", "expected": "confirmed"}
        self.assertEqual(self.client.post(reverse("commerce:delivery_handover", args=[other.reference]), start_data).status_code, 403)
        self.assertRedirects(self.client.post(endpoint, start_data), reverse("commerce:delivery") + "?tab=dispatched",
                             fetch_redirect_response=False)
        assigned.refresh_from_db()
        started_at = assigned.driver_started_at
        self.assertIsNotNone(started_at)
        self.assertEqual((assigned.status, assigned.payment_arrangement.status), ("dispatched", "due"))
        self.assertTrue(assigned.delivery_proof_required)
        self.assertEqual(assigned.delivery_origin, self.settings.delivery_origin)
        self.assertEqual(assigned.delivery_destination, {"lat": "14.590000", "lng": "121.060000"})
        self.client.post(endpoint, start_data)
        assigned.refresh_from_db()
        self.assertEqual(assigned.driver_started_at, started_at)
        page = self.client.get(reverse("commerce:delivery"))
        self.assertContains(page, assigned.number)
        self.assertNotContains(page, other.number)
        self.assertEqual({item["key"]: item["count"] for item in page.context["tabs"]},
                         {"preparing": 0, "prepared": 0, "dispatched": 1, "delivered": 0, "mine": 1})
        self.assertEqual(self.client.post(reverse("commerce:delivery_handover", args=[other.reference]),
            {"workspace_revision": rev}).status_code, 403)
        self.assertEqual(self.client.post(reverse("commerce:review", args=[assigned.reference]),
            {"workspace_revision": rev, "operation": "payment_collect", "expected": "dispatched",
             "expected_payment": "due", "received_amount": "100", "actual_receipt": "on"}).status_code, 403)
        endpoint = reverse("commerce:delivery_handover", args=[assigned.reference])
        tracking_data = {"workspace_revision": rev, "operation": "track_start",
                         "latitude": "14.585", "longitude": "121.055", "accuracy": "12"}
        self.assertEqual(self.client.post(reverse("commerce:delivery_handover", args=[other.reference]), tracking_data).status_code, 403)
        rejected = self.client.post(endpoint, {**tracking_data, "latitude": "91"})
        self.assertEqual(rejected.status_code, 400)
        started = self.client.post(endpoint, tracking_data)
        self.assertEqual(started.status_code, 200, started.content)
        key = started.json()["tracking_key"]
        read = self.client.get(reverse("commerce:delivery"), {"tracking": str(assigned.reference)})
        self.assertTrue(read.json()["active"])
        self.assertEqual(read.json()["driver"]["lat"], "14.585000")
        self.assertEqual(read.json()["motion"], "unknown")
        self.assertEqual(read.json()["started"], started_at.isoformat())
        self.assertNotIn("tracking_key", read.json())
        # GPS movement is estimated from successive fresh reports, never from a stale location.
        OrderRequest.objects.filter(pk=assigned.pk).update(driver_location_at=timezone.now() - timedelta(seconds=20))
        moved = self.client.post(endpoint, {**tracking_data, "operation": "track_update", "tracking_key": key,
                                           "latitude": "14.586000"})
        self.assertEqual(moved.json()["motion"], "moving")
        OrderRequest.objects.filter(pk=assigned.pk).update(driver_location_at=timezone.now() - timedelta(seconds=20))
        stationary = self.client.post(endpoint, {**tracking_data, "operation": "track_update", "tracking_key": key,
                                                "latitude": "14.586000"})
        self.assertEqual(stationary.json()["motion"], "stationary")
        OrderRequest.objects.filter(pk=assigned.pk).update(driver_location_at=timezone.now() - timedelta(minutes=3))
        stale = self.client.get(reverse("commerce:delivery"), {"tracking": str(assigned.reference)})
        self.assertEqual((stale.json()["active"], stale.json()["driver"], stale.json()["motion"]), (False, {}, "offline"))
        self.owner_login()
        monitor = self.client.get(reverse("commerce:delivery"), {"tab": "dispatched"})
        self.assertContains(monitor, "data-live-map")
        self.assertContains(monitor, "Delivery started")
        self.client.force_login(driver)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})
        rev = self.client.session[KEY]["revision"]
        tracking_data["workspace_revision"] = rev
        self.assertEqual(self.client.get(reverse("commerce:delivery"), {"tracking": str(other.reference)}).status_code, 404)
        # A nonexistent or invalid image cannot mark the parcel delivered.
        self.client.post(endpoint, {"workspace_revision": rev})
        assigned.refresh_from_db()
        self.assertIsNone(assigned.handed_over_at)
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.post(endpoint, {"workspace_revision": rev, "proof": SimpleUploadedFile("bad.png", b"not an image")})
        assigned.refresh_from_db()
        self.assertIsNone(assigned.handed_over_at)
        self.assertEqual(self.client.post(reverse("commerce:delivery_handover", args=[assigned.reference]),
            {"workspace_revision": rev, "proof": self.delivery_photo()}).status_code, 302)
        assigned.refresh_from_db()
        self.assertIsNotNone(assigned.handed_over_at)
        self.assertEqual(assigned.payment_arrangement.status, "due")
        self.assertTrue(assigned.delivery_proof_key.startswith("order_delivery/"))
        self.assertIsNone(assigned.driver_tracking_key)
        self.assertEqual(assigned.driver_location, {})
        self.assertEqual(self.client.post(endpoint, {**tracking_data, "operation": "track_update", "tracking_key": key}).status_code, 400)
        proof = self.client.get(reverse("commerce:delivery"), {"proof": str(assigned.reference)})
        self.assertEqual(proof.status_code, 200)
        self.assertIn("attachment", proof.headers["Content-Disposition"])
        self.assertTrue(b"".join(proof.streaming_content))
        self.assertEqual(self.client.get(reverse("commerce:delivery"), {"proof": str(other.reference)}).status_code, 404)

        from apps.commerce.models import DriverCashCollection, DriverCashRemittance
        from uuid import uuid4
        report = {"workspace_revision": rev, "operation": "report_cash", "received_amount": "100.00",
                  "collection_reference": "DRIVER-TEST", "actual_receipt": "on"}
        self.assertEqual(self.client.post(reverse("commerce:delivery_handover", args=[other.reference]),
            report).status_code, 403)
        self.assertEqual(self.client.post(reverse("commerce:delivery_handover", args=[assigned.reference]),
            report).status_code, 302)
        collection = DriverCashCollection.objects.get(order=assigned)
        self.assertEqual((collection.driver_id, collection.reported_by_id), (driver.pk, driver.pk))
        self.assertEqual(collection.outstanding, Decimal("100.00"))
        acknowledgment = self.client.get(reverse("commerce:delivery"), {"acknowledgment": assigned.reference})
        self.assertContains(acknowledgment, "Cash collection acknowledgment")
        self.assertContains(acknowledgment, "DRIVER-TEST")
        self.assertContains(acknowledgment, "100.00")
        self.assertContains(self.client.get(reverse("commerce:delivery"), {"slip": assigned.reference}),
                            "Driver cash already reported")
        self.assertEqual(self.client.get(reverse("commerce:delivery"), {"acknowledgment": other.reference}).status_code, 404)
        summary = self.client.get(reverse("commerce:delivery"), {"tab": "delivered"}).context["cash_summary"]
        self.assertEqual(len(summary), 1)
        self.assertEqual(summary[0]["outstanding"], Decimal("100.00"))
        history = self.client.get(reverse("commerce:delivery"), {"tab": "mine"})
        self.assertContains(history, assigned.number)
        self.assertNotContains(history, other.number)
        self.assertEqual(history.context["page"][0].cash_label, "To remit")
        self.assertEqual(history.context["page"][0].cash_outstanding, Decimal("100.00"))
        self.assertNotContains(history, "Verify cash surrendered")
        self.assertEqual(OrderRequest.objects.get(pk=assigned.pk).payment_arrangement.status, "due")
        self.assertEqual(self.client.post(reverse("commerce:review", args=[assigned.reference]),
            {"workspace_revision": rev, "operation": "payment_remit", "expected": "dispatched",
             "expected_payment": "due", "received_amount": "100", "actual_receipt": "on",
             "collection_reference": "FORGED", "remittance_key": str(uuid4())}).status_code, 403)
        self.assertFalse(DriverCashRemittance.objects.exists())
        self.assertEqual(self.client.get(reverse("treasury:index") + "?tab=driver_cash").status_code, 403)

        # A separate clerk with Delivery Management manage permission can
        # count and accept partial/full remittances, not record driver collection.
        dispatcher_position = JobPosition.objects.create(business_entity=self.business, code="dispatcher", title="Dispatcher")
        clerk = User.objects.create_user(username="dispatcher", email="dispatcher@example.test", store=self.branch)
        clerk_member = BusinessEntityStaffMembership.objects.create(business_entity=self.business, user=clerk,
                                                            created_by=self.owner, restricted_login=True)
        UserStoreAssignment.objects.create(user=clerk, store=self.branch)
        PersonnelPositionAssignment.objects.create(membership=clerk_member, position=dispatcher_position)
        JobPositionPageAccess.objects.create(position=dispatcher_position, page_id="commerce.delivery", is_allowed=True)
        for cap in ResourceCapability.objects.filter(resource__module_id="aes.commerce.delivery",
                resource__code="deliveries", action__code__in=["view", "manage"]):
            JobPositionCapability.objects.create(position=dispatcher_position, capability=cap)
        cash = {"workspace_revision": rev, "operation": "remit_cash", "expected": "dispatched", "expected_payment": "due",
                "received_amount": "40", "collection_reference": "REC-0001", "actual_receipt": "on", "remittance_key": str(uuid4())}
        self.assertEqual(self.client.post(manage, cash).status_code, 403)
        self.client.force_login(clerk)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})
        cash["workspace_revision"] = self.client.session[KEY]["revision"]
        delivered_queue = self.client.get(reverse("commerce:delivery"), {"tab": "delivered", "cod_pending": "1"})
        self.assertContains(delivered_queue, "Verify cash surrendered")
        self.assertEqual(delivered_queue.context["cod_pending_count"], 1)
        self.assertEqual(self.client.post(manage, cash).status_code, 302)
        collection.refresh_from_db()
        self.assertEqual(collection.outstanding, Decimal("60.00"))
        summary = self.client.get(reverse("commerce:delivery"), {"tab": "delivered"}).context["cash_summary"]
        self.assertEqual((summary[0]["received"], summary[0]["outstanding"]), (Decimal("40.00"), Decimal("60.00")))
        self.assertEqual(OrderRequest.objects.get(pk=assigned.pk).payment_arrangement.status, "due")
        self.assertEqual(self.client.post(manage, cash).status_code, 302)
        self.assertEqual(collection.remittances.count(), 1)
        self.client.post(manage, {**cash, "received_amount": "61", "collection_reference": "OVER",
                                 "remittance_key": str(uuid4())})
        self.assertEqual(collection.outstanding, Decimal("60.00"))
        self.client.post(manage, {**cash, "received_amount": "60", "collection_reference": "REC-0002",
                                 "remittance_key": str(uuid4())})
        self.assertEqual(collection.outstanding, Decimal("0.00"))
        self.assertEqual(OrderRequest.objects.get(pk=assigned.pk).payment_arrangement.status, "collected")
        self.assertEqual(set(collection.remittances.values_list("received_by_id", flat=True)), {clerk.pk})
        self.assertFalse(Sale.objects.filter(online_order=assigned).exists())

    def test_order_reference_search_matches_displayed_number_and_uuid(self):
        self.buyer_login()
        self.add()
        self.submit()
        order = OrderRequest.objects.get()
        self.add()
        self.submit(note="Separate request")
        other = OrderRequest.objects.exclude(pk=order.pk).get()
        self.owner_login()
        url = reverse("commerce:queue")
        for query in (order.number, order.number.lower(), order.number[4:], str(order.reference),
                      order.reference.hex, order.number[4:12]):
            with self.subTest(query=query):
                page = self.client.get(url, {"q": query})
                self.assertEqual(page.status_code, 200)
                self.assertEqual(list(page.context["page"].object_list), [order])
        self.assertIn(order, self.client.get(url, {"q": "Demo Ana"}).context["page"].object_list)
        self.assertEqual(list(self.client.get(url, {"q": "invalid-ref"}).context["page"].object_list), [])
        self.assertEqual(list(self.client.get(url, {"q": order.number, "status": "completed"}).context["page"].object_list), [])

    @override_settings(ERP_UNIFIED_PERMISSIONS_ENABLED=True)
    def test_preparation_claims_are_exclusive_and_workers_can_prepare_in_parallel(self):
        from apps.accounts.models import BusinessEntityStaffMembership, UserStoreAssignment
        from apps.organization.models import JobPosition, PersonnelPositionAssignment, JobPositionPageAccess, JobPositionCapability
        from apps.core.models import ResourceCapability
        from apps.core.action_registry import PREPARATION_ACTIONS
        position = JobPosition.objects.create(business_entity=self.business, code="prep", title="Preparation")
        JobPositionPageAccess.objects.create(position=position, page_id="commerce.preparation", is_allowed=True)
        for cap in ResourceCapability.objects.filter(resource__module_id=PREPARATION_ACTIONS[0].module,
                resource__code="preparation", action__code__in=["view", "prepare"]):
            JobPositionCapability.objects.create(position=position, capability=cap)
        workers = []
        for username in ("worker_a", "worker_b"):
            user = User.objects.create_user(username=username, email=f"{username}@example.test", store=self.branch)
            member = BusinessEntityStaffMembership.objects.create(business_entity=self.business, user=user,
                                                                created_by=self.owner, restricted_login=True)
            UserStoreAssignment.objects.create(user=user, store=self.branch)
            PersonnelPositionAssignment.objects.create(membership=member, position=position)
            workers.append(user)
        self.buyer_login()
        for _ in range(2):
            self.add()
            self.submit(kind="order")
        first, second = OrderRequest.objects.order_by("pk")
        rev = self.owner_login()
        for order in (first, second):
            self.client.post(reverse("commerce:review", args=[order.reference]),
                {"workspace_revision": rev, "operation": "confirm", "expected": "submitted"})

        def login(worker):
            self.client.force_login(worker)
            self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
            self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})
            return self.client.session[KEY]["revision"]

        def action(order, expected, operation, **extra):
            result = self.client.post(reverse("commerce:prepare", args=[order.reference]),
                                      {"workspace_revision": rev, "expected": expected, "operation": operation, **extra})
            self.assertEqual(result.status_code, 302)
            order.refresh_from_db()

        rev = login(workers[0])
        action(first, "queued", "start")
        self.assertEqual(first.preparing_by_id, workers[0].pk)
        self.assertIsNotNone(first.preparing_at)
        queue = reverse("commerce:preparation")
        self.assertContains(self.client.get(queue, {"tab": "mine"}), first.number)
        self.assertNotContains(self.client.get(queue, {"tab": "mine"}), second.number)
        rev = login(workers[1])
        action(first, "queued", "start")
        action(first, "preparing", "prepared")
        action(first, "preparing", "release")
        self.assertEqual((first.preparation, first.preparing_by_id), ("preparing", workers[0].pk))
        action(second, "queued", "start")
        self.assertEqual(second.preparing_by_id, workers[1].pk)
        self.assertContains(self.client.get(queue, {"tab": "preparing", "per_page": 100}), first.number)
        self.assertContains(self.client.get(queue, {"tab": "mine"}), second.number)
        action(second, "preparing", "prepared")
        self.assertEqual((second.preparation, second.prepared_by_id), ("prepared", workers[1].pk))
        self.assertEqual(second.payment_arrangement.status, "due")
        rev = self.owner_login()
        action(first, "preparing", "release")
        self.assertEqual(first.preparation, "preparing")
        action(first, "preparing", "release", note="Reassign after shift ended")
        self.assertEqual((first.preparation, first.preparing_by_id), ("queued", None))
        rev = login(workers[1])
        action(first, "queued", "start")
        action(first, "preparing", "prepared")
        self.assertEqual(first.prepared_by_id, workers[1].pk)
        self.assertEqual(OrderNotice.objects.filter(order=first, status="preparing").count(), 1)
        self.buyer_login()
        detail = self.client.get(self.url("order_detail", first.reference))
        self.assertContains(detail, "Order progress")
        self.assertContains(detail, "Ready for pickup")
        self.assertContains(detail, "What’s next:")
        self.assertNotContains(detail, "worker_b")

    def test_customer_progress_is_separate_from_payment_and_has_quotation_path(self):
        from .progress import order_progress
        self.buyer_login()
        self.add()
        self.submit(kind="order")
        order = OrderRequest.objects.get()
        stages = [
            ("submitted", "", False, "Order placed"),
            ("confirmed", "queued", False, "Confirmed"),
            ("confirmed", "preparing", False, "Preparing"),
            ("confirmed", "prepared", False, "Prepared"),
            ("dispatched", "prepared", False, "Out for delivery"),
            ("dispatched", "prepared", True, "Delivered"),
        ]
        order.method = "delivery"
        for status, prep, handed, label in stages:
            order.status, order.preparation = status, prep
            order.handed_over_at = timezone.now() if handed else None
            progress = order_progress(order, [])
            self.assertEqual([step["label"] for step in progress["steps"] if step["state"] == "current"], [label])
        order.status = "completed"
        self.assertTrue(order_progress(order, [])["complete"])
        order.status = "cancelled"
        progress = order_progress(order, [])
        self.assertTrue(progress["stopped"])
        self.assertFalse(any(step["state"] == "current" for step in progress["steps"]))
        order.status, order.kind = "review", "rfq"
        progress = order_progress(order, [])
        self.assertEqual([step["label"] for step in progress["steps"]], ["Request sent", "Seller review"])


    def test_delivery_tabs_partition_scoped_orders_and_prioritize_due_cod(self):
        from uuid import uuid4
        from apps.commerce.models import PaymentArrangement
        from apps.stores.models import Store

        def order(status, preparation="", **extra):
            values = dict(submission_key=uuid4(), buyer=self.buyer, storefront=self.shop,
                          business=self.business, branch=self.branch, kind="order", method="delivery",
                          address="Example address", customer_name="Demo Ana", status=status,
                          preparation=preparation)
            values.update(extra)
            return OrderRequest.objects.create(**values)

        queued = order("confirmed", "queued")
        preparing = order("confirmed", "preparing")
        prepared = order("confirmed", "prepared")
        legacy = order("confirmed")
        in_transit = order("dispatched", "prepared")
        handed_over = order("dispatched", "prepared", handed_over_at=timezone.now(), driver=self.owner)
        settled = order("dispatched", "prepared", handed_over_at=timezone.now(), driver=self.owner)
        completed = order("completed", "prepared")
        PaymentArrangement.objects.create(order=handed_over, method="cod", status="due", amount=100)
        PaymentArrangement.objects.create(order=settled, method="cod", status="collected", amount=100)
        order("submitted")
        order("cancelled")
        order("confirmed", "prepared", method="pickup", address="")
        branch = Store.objects.create(business_entity=self.business, code="DEL-OTHER", name="Other delivery branch")
        order("confirmed", "prepared", branch=branch)

        self.owner_login()
        url = reverse("commerce:delivery")
        expected = {"preparing": {queued.pk, preparing.pk}, "prepared": {prepared.pk, legacy.pk},
                    "dispatched": {in_transit.pk}, "delivered": {handed_over.pk, settled.pk, completed.pk}}
        for tab, ids in expected.items():
            response = self.client.get(url, {"tab": tab})
            self.assertEqual(response.status_code, 200)
            self.assertEqual({item.pk for item in response.context["page"]}, ids)
            self.assertEqual({item["key"]: item["count"] for item in response.context["tabs"]},
                             {key: len(values) for key, values in expected.items()} | {"mine": 2})
            self.assertEqual(response.context["cod_pending_count"], 1)
        self.assertEqual(self.client.get(url).context["tab"], "prepared")
        delivered = self.client.get(url, {"tab": "delivered"})
        self.assertEqual(delivered.context["page"][0].pk, handed_over.pk)
        due = self.client.get(url, {"tab": "delivered", "cod_pending": "1"})
        self.assertEqual([item.pk for item in due.context["page"]], [handed_over.pk])
        self.assertContains(due, "COD pending (1)")
        self.assertEqual(handed_over.payment_arrangement.status, "due")
        search = self.client.get(url, {"tab": "delivered", "q": handed_over.number, "per_page": "50"})
        self.assertEqual([item.pk for item in search.context["page"]], [handed_over.pk])
        self.assertEqual(search.context["per_page"], "50")

        # Large queues still count all results and paginate only the selected stage.
        for _ in range(26):
            order("confirmed", "queued")
        page = self.client.get(url, {"tab": "preparing", "q": "Demo Ana", "per_page": "25"})
        self.assertEqual(page.context["page"].paginator.count, 28)
        self.assertEqual(len(page.context["page"]), 25)
        self.assertContains(page, "?tab=preparing&amp;q=Demo%20Ana&amp;per_page=25&amp;page=2")
        next_page = self.client.get(url, {"tab": "preparing", "q": "Demo Ana", "per_page": "25", "page": "2"})
        self.assertEqual(len(next_page.context["page"]), 3)
        self.assertEqual(next_page.context["tab"], "preparing")

    def test_my_deliveries_daily_history_and_outstanding_cash(self):
        from datetime import datetime, time, timedelta
        from uuid import uuid4
        from apps.commerce.models import DriverCashCollection, DriverCashRemittance, PaymentArrangement
        from apps.stores.models import Store

        day = timezone.localdate()
        now = timezone.make_aware(datetime.combine(day, time(12)))
        old = now - timedelta(days=2)
        def order(**extra):
            values = dict(submission_key=uuid4(), buyer=self.buyer, storefront=self.shop,
                          business=self.business, branch=self.branch, kind="order", method="delivery",
                          address="Example address", customer_name="Customer", status="dispatched",
                          preparation="prepared", currency="PHP", driver=self.owner,
                          driver_assigned_at=now, driver_started_at=now, handed_over_at=now)
            values.update(extra)
            return OrderRequest.objects.create(**values)

        def cash(o, amount, receipts=()):
            PaymentArrangement.objects.create(order=o, method="cod",
                status="collected" if sum(receipts) == amount else "due", amount=amount)
            collection = DriverCashCollection.objects.create(order=o, driver=o.driver,
                reported_by=o.driver, amount=amount, reference="REPORT")
            for i, received in enumerate(receipts):
                DriverCashRemittance.objects.create(collection=collection, key=uuid4(), amount=received,
                    reference=f"REMIT-{i+1:03d}", received_by=self.owner)

        partial = order()
        cash(partial, 100, (20, 20))
        full = order(status="completed")
        cash(full, 60, (60,))
        unreported = order()
        PaymentArrangement.objects.create(order=unreported, method="cod", status="due", amount=80)
        prepaid = order()
        PaymentArrangement.objects.create(order=prepaid, method="gcash", status="verified", amount=90)
        cancelled = order(status="cancelled", handed_over_at=None, driver_started_at=None)
        legacy = order(driver_assigned_at=None, driver_started_at=None, handed_over_at=None)
        earlier = order(driver_assigned_at=old, driver_started_at=old, handed_over_at=old)
        cash(earlier, 50)
        foreign = order(driver=self.buyer)
        cash(foreign, 100)
        branch = Store.objects.create(business_entity=self.business, code="HIST-OTHER", name="Other branch")
        cross_branch = order(branch=branch)
        cash(cross_branch, 100)
        pickup = order(method="pickup", address="")
        self.owner_login()
        url = reverse("commerce:delivery")
        page = self.client.get(url, {"tab": "mine"})
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context["mine_day"], day.isoformat())
        results = {o.pk: o for o in page.context["page"]}
        self.assertEqual(set(results), {partial.pk, full.pk, unreported.pk, prepaid.pk, cancelled.pk, legacy.pk})
        self.assertEqual(results[partial.pk].cash_label, "Partial remittance")
        self.assertEqual(results[partial.pk].cash_outstanding, Decimal("60"))
        self.assertEqual(results[full.pk].cash_label, "Fully surrendered")
        self.assertEqual(results[unreported.pk].cash_label, "Report actual collection")
        self.assertEqual(results[prepaid.pk].cash_label, "No driver cash required")
        self.assertContains(page, "REMIT-001")
        self.assertContains(page, "REMIT-002")
        self.assertNotContains(page, foreign.number)
        self.assertNotContains(page, cross_branch.number)
        self.assertNotContains(page, pickup.number)
        self.assertEqual(page.context["mine_summary"], [{"currency": "PHP", "reported": Decimal("160"),
            "received": Decimal("100"), "outstanding": Decimal("60")}])
        self.assertEqual(page.context["mine_pending_count"], 2)
        self.assertContains(page, "?tab=delivered&amp;q=" + partial.number)
        pending = self.client.get(url, {"tab": "mine", "cash_due": "1"})
        self.assertEqual({o.pk for o in pending.context["page"]}, {partial.pk, earlier.pk})
        self.assertEqual(pending.context["mine_summary"], [{"currency": "PHP", "reported": Decimal("150"),
            "received": Decimal("40"), "outstanding": Decimal("110")}])
        previous = self.client.get(url, {"tab": "mine", "day": old.date().isoformat()})
        self.assertEqual([o.pk for o in previous.context["page"]], [earlier.pk])
        for query in (partial.number, partial.number.removeprefix("REQ-")):
            found = self.client.get(url, {"tab": "mine", "q": query})
            self.assertEqual([o.pk for o in found.context["page"]], [partial.pk])
        # All matching rows contribute to totals on each page.
        for _ in range(26):
            order(status="confirmed", handed_over_at=None, driver_started_at=None)
        page = self.client.get(url, {"tab": "mine", "per_page": "25", "page": "2"})
        self.assertEqual(page.context["page"].paginator.count, 32)
        self.assertEqual(len(page.context["page"]), 7)
        self.assertEqual(page.context["mine_summary"][0]["outstanding"], Decimal("60"))

    def test_delivery_document_available_at_preparation_before_dispatch(self):
        from datetime import timedelta
        from apps.commerce.models import DriverCashCollection
        from apps.commerce.documents import collection_reference

        self.settings.delivery = True
        self.settings.save(update_fields=["delivery"])
        self.buyer_login()
        self.add()
        self.submit(kind="order", method="delivery", address="Customer delivery location",
                    requested_date=(timezone.localdate() + timedelta(days=1)).isoformat())
        order = OrderRequest.objects.get()
        detail = reverse("customer_portal:order_detail", args=[order.reference])
        seller = reverse("commerce:detail", args=[order.reference])
        prep = reverse("commerce:preparation")
        delivery = reverse("commerce:delivery")
        self.assertEqual(self.client.get(detail, {"document": "slip"}).status_code, 404)
        rev = self.owner_login()
        self.client.post(reverse("commerce:review", args=[order.reference]),
                         {"workspace_revision": rev, "operation": "confirm", "expected": "submitted"})
        self.assertEqual(self.client.get(prep, {"slip": order.reference}).status_code, 404)
        self.assertEqual(self.client.get(seller, {"document": "slip"}).status_code, 404)
        self.prepare_order(order, rev)
        self.assertContains(self.client.get(prep, {"tab": "prepared"}), "Delivery slip")
        slip = self.client.get(prep, {"slip": order.reference})
        self.assertContains(slip, order.number)
        self.assertContains(slip, "Cash to collect on delivery")
        self.assertContains(slip, "Rice")
        self.assertContains(slip, "Print / Save as PDF")
        self.assertContains(self.client.get(seller), "Order documents")
        self.assertEqual(self.client.get(seller, {"document": "slip"}).status_code, 200)
        self.assertEqual(self.client.get(delivery, {"acknowledgment": order.reference}).status_code, 404)
        self.assertEqual(self.client.get(prep, {"acknowledgment": order.reference}).status_code, 404)
        self.assertEqual(order.payment_arrangement.status, "due")
        self.assertFalse(Sale.objects.exists())
        self.buyer_login()
        self.assertContains(self.client.get(detail), "Delivery slip")
        self.assertContains(self.client.get(detail, {"document": "slip"}), order.number)
        self.assertEqual(self.client.get(detail, {"document": "acknowledgment"}).status_code, 404)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(detail, {"document": "slip"}).status_code, 404)

        rev = self.owner_login()
        self.client.post(reverse("commerce:delivery_manage", args=[order.reference]),
            {"workspace_revision": rev, "expected": "confirmed", "operation": "assign", "driver": self.owner.pk})
        endpoint = reverse("commerce:delivery_handover", args=[order.reference])
        self.client.post(endpoint, {"workspace_revision": rev, "operation": "start_delivery", "expected": "confirmed"})
        self.client.post(endpoint, {"workspace_revision": rev, "proof": self.delivery_photo()})
        order.refresh_from_db()
        self.assertIsNotNone(order.handed_over_at)
        self.client.post(endpoint, {"workspace_revision": rev, "operation": "report_cash",
            "received_amount": str(order.payment_arrangement.amount), "collection_reference": "", "actual_receipt": "on"})
        collection = DriverCashCollection.objects.get(order=order)
        self.assertEqual(collection.reference, collection_reference(order))
        self.assertContains(self.client.get(delivery, {"tab": "mine"}), "Cash acknowledgment")
        self.buyer_login()
        ack = self.client.get(detail, {"document": "acknowledgment"})
        self.assertContains(ack, collection.reference)
        self.assertContains(ack, "Cash collection acknowledgment")
        self.assertEqual(OrderRequest.objects.get(pk=order.pk).payment_arrangement.status, "due")
        self.assertFalse(Sale.objects.exists())
