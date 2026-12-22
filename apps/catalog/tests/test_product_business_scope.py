from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.catalog.models import Category, UnitOfMeasurement, Product, ProductBarcode, ProductVariant
from apps.core.factories import make_product, make_store, stock_in
from apps.core.testing import RoleTestCase
from apps.stores.models import BusinessEntity

from .test_catalog import product_post


class ProductBusinessScopeTests(RoleTestCase):
    def setUp(self):
        self.business = BusinessEntity.objects.create(code="A", registered_name="Alpha")
        self.other = BusinessEntity.objects.create(code="B", registered_name="Beta")
        self.store, self.warehouse = make_store(business_entity=self.business)
        self.manager.store = self.store
        self.manager.save(update_fields=["store"])
        self.client.force_login(self.manager)
        self.local = make_product("Sample Local")
        self.foreign = make_product("Sample Foreign")
        self.legacy = make_product("Sample Legacy")
        for variant, business in ((self.local, self.business), (self.foreign, self.other)):
            variant.product.business_entity = business
            variant.product.save(update_fields=["business_entity"])

    def test_list_search_and_export_only_show_local_products(self):
        page = self.client.get(reverse("catalog:product_list"))
        self.assertContains(page, "Sample Local")
        self.assertNotContains(page, "Sample Foreign")
        self.assertNotContains(page, "Sample Legacy")
        results = self.client.get(reverse("catalog:api_variant_search"), {"q": "Sample"}).json()["results"]
        self.assertEqual([row["id"] for row in results], [self.local.pk])
        csv = self.client.get(reverse("catalog:product_export")).content.decode("utf-8-sig")
        self.assertIn(self.local.sku, csv)
        self.assertNotIn(self.foreign.sku, csv)
        self.assertNotIn(self.legacy.sku, csv)

    def test_create_ignores_posted_business(self):
        category = Category.objects.create(business_entity=self.business, name="Local category", code="LOCAL")
        unit = UnitOfMeasurement.objects.create(business_entity=self.business, name="Local piece", abbreviation="LPC")
        data = product_post(category, unit, business_entity=self.other.pk)
        response = self.client.post(reverse("catalog:product_create"), data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Product.objects.get(name="Test Noodles").business_entity_id, self.business.pk)

    def test_foreign_product_and_children_are_unavailable(self):
        variant = self.foreign
        barcode = ProductBarcode.objects.create(variant=variant, code="FOREIGN")
        for action, pk in (("product_detail", variant.product_id), ("product_edit", variant.product_id),
                           ("variant_create", variant.product_id), ("variant_edit", variant.pk),
                           ("variant_label", variant.pk), ("barcode_create", variant.pk)):
            with self.subTest(action=action):
                self.assertEqual(self.client.get(reverse("catalog:" + action, args=[pk])).status_code, 404)
        for action, pk in (("product_toggle", variant.product_id), ("variant_toggle", variant.pk),
                           ("barcode_delete", barcode.pk)):
            with self.subTest(action=action):
                self.assertEqual(self.client.post(reverse("catalog:" + action, args=[pk])).status_code, 404)
        self.assertTrue(ProductBarcode.objects.filter(pk=barcode.pk).exists())

    def test_bulk_archive_and_cleanup_ignore_foreign_products(self):
        pk = self.foreign.product_id
        self.client.post(reverse("catalog:product_bulk_status"), {"product_ids": [pk], "action": "archive"})
        self.client.post(reverse("catalog:product_cleanup_execute"), {"selected_products": [pk]})
        self.assertTrue(Product.objects.get(pk=pk).is_active)

    def upload(self, rows):
        data = "sku,name,category,base_unit,selling_price\n" + rows
        file = SimpleUploadedFile("items.csv", data.encode())
        return self.client.post(reverse("catalog:product_import"), {"file": file})

    def test_import_creates_local_sku_without_modifying_foreign_product(self):
        row = "NEW-1,New item,General,pcs,25\n"
        response = self.upload(row + f"{self.foreign.sku},Local copy,General,pcs,25\n")
        self.assertEqual(response.status_code, 302)
        local = ProductVariant.objects.get(sku=self.foreign.sku, product__business_entity=self.business)
        self.assertEqual(local.product.name, "Local copy")
        self.assertEqual(Product.objects.get(pk=self.foreign.product_id).name, "Sample Foreign")
        self.assertEqual(self.upload(row + "BAD,Invalid,Missing,pcs,10\n").status_code, 200)
        self.assertEqual(ProductVariant.objects.get(sku="NEW-1").product.business_entity_id, self.business.pk)

    def test_stock_totals_and_history_exclude_another_business(self):
        _, other_warehouse = make_store(code="OTHER", is_default=False, business_entity=self.other)
        stock_in(self.local, self.warehouse, 3)
        # Simulate historical records predating validation at ledger entry.
        from apps.inventory.models import StockLevel, StockMovement
        StockLevel.objects.create(variant=self.local, warehouse=other_warehouse, quantity=7)
        movement = StockMovement.objects.get(variant=self.local)
        movement.pk = None
        movement.warehouse = other_warehouse
        movement.save()
        page = self.client.get(reverse("catalog:product_list"))
        self.assertEqual(list(page.context["page_obj"])[0].stock_total, 3)
        detail = self.client.get(reverse("catalog:product_detail", args=[self.local.product_id]))
        for key in ("stock_rows", "movements"):
            self.assertEqual([row.warehouse_id for row in detail.context[key]], [self.warehouse.pk])
