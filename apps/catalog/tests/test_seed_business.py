from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.catalog.business_seed import PRODUCTS, samples
from apps.catalog.ean import is_valid_ean13
from apps.catalog.models import Category, Product, ProductBarcode, ProductVariant
from apps.core.factories import make_product, make_store
from apps.customers.models import Customer
from apps.inventory import services as stock
from apps.inventory.models import Batch, StockLevel, StockMovement
from apps.stores.models import BusinessEntity, Store, Warehouse
from apps.suppliers.models import Supplier


class BusinessSeedTests(TestCase):
    def setUp(self):
        self.a = BusinessEntity.objects.create(code="AX", registered_name="Alexis Minimart")
        self.b = BusinessEntity.objects.create(code="BX", registered_name="Other")
        self.branch, self.wh = make_store("MAIN", business_entity=self.a)
        self.other, self.remote = make_store("REMOTE", business_entity=self.b)

    def seed(self, *args, code="AX"):
        out = StringIO()
        call_command("seed_business", "--business-code", code, *args, stdout=out)
        return out.getvalue()

    def test_preview_is_read_only_even_with_empty_catalog(self):
        with CaptureQueriesContext(connection) as queries:
            output = self.seed()
        for query in queries:
            self.assertNotRegex(query["sql"].upper(), r"\b(INSERT|UPDATE|DELETE|REPLACE|ALTER|CREATE)\b")
        self.assertIn(f"Products to create {len(PRODUCTS)}", output)
        self.assertIn("No changes made", output)
        self.assertFalse(Category.objects.exists())
        self.assertFalse(Product.objects.exists())

    def test_exact_target_and_ambiguous_branches(self):
        call_command("seed_business", "--business-name", "Alexis Minimart", "--dry-run", stdout=StringIO())
        with self.assertRaises(CommandError):
            self.seed("--apply", code="MISSING")
        with self.assertRaises(CommandError):
            self.seed("--warehouse-code", self.remote.code, "--apply")
        with self.assertRaises(CommandError):
            self.seed("--store-code", self.other.code)
        make_store("SECOND", is_default=False, business_entity=self.a)
        with self.assertRaises(CommandError):
            self.seed("--apply")
        self.seed("--store-code", self.branch.code, "--dry-run")
        self.assertFalse(Product.objects.exists())

    def test_inactive_and_missing_defaults_stop_before_writes(self):
        Warehouse.objects.filter(pk=self.wh.pk).update(is_default=False)
        with self.assertRaises(CommandError):
            self.seed("--apply")
        Store.objects.filter(pk=self.branch.pk).update(is_active=False)
        with self.assertRaises(CommandError):
            self.seed("--store-code", self.branch.code, "--warehouse-code", self.wh.code, "--apply")
        self.assertEqual(Warehouse.objects.count(), 2)

    def test_full_catalog_and_idempotent_rerun_after_stock_change(self):
        self.seed("--apply")
        self.assertEqual(Product.objects.filter(business_entity=self.a).count(), len(PRODUCTS))
        self.assertEqual(StockMovement.objects.filter(warehouse=self.wh).count(), len(PRODUCTS))
        self.assertEqual(Batch.objects.count(), sum(bool(row[-1]) for row in PRODUCTS))
        codes = list(ProductBarcode.objects.values_list("code", flat=True))
        self.assertEqual(len(set(codes)), len(PRODUCTS))
        self.assertTrue(all(is_valid_ean13(code) for code in codes))
        self.assertEqual(Supplier.objects.filter(business_entity=self.a).count(), 4)
        self.assertEqual(Customer.objects.filter(business_entity=self.a).count(), 5)
        self.assertFalse(StockLevel.objects.filter(warehouse=self.remote).exists())
        item = ProductVariant.objects.get(sku="DEMO-0001")
        stock.post_movement(warehouse=self.wh, variant=item, quantity=-2,
                            movement_type=StockMovement.Type.ADJUSTMENT)
        self.assertIn("Products to create 0", self.seed("--apply"))
        self.assertEqual(stock.on_hand(item, self.wh), 22)
        self.assertEqual(StockMovement.objects.count(), len(PRODUCTS) + 1)

    def test_same_identifiers_in_another_business_are_independent(self):
        self.seed("--apply", "--limit", "2", code="BX")
        self.seed("--apply", "--limit", "2")
        self.assertEqual(ProductVariant.objects.filter(sku="DEMO-0001").count(), 2)
        self.assertEqual(StockLevel.objects.filter(warehouse=self.remote).count(), 2)
        self.assertEqual(StockLevel.objects.filter(warehouse=self.wh).count(), 2)

    def test_existing_barcode_conflict_preserves_existing_product(self):
        existing = make_product("Existing product", business_entity=self.a)
        ProductBarcode.objects.create(variant=existing, code=next(samples(1)).barcode)
        for option in ("--dry-run", "--apply"):
            with self.assertRaises(CommandError):
                self.seed(option)
        self.assertEqual(Product.objects.count(), 1)
        self.assertFalse(Supplier.objects.exists())

    def test_failed_stock_write_rolls_back_contacts_catalog_and_ledger(self):
        with patch("apps.catalog.business_seed.stock.post_movement", side_effect=stock.StockError("failed")):
            with self.assertRaises(CommandError):
                self.seed("--limit", "2", "--apply")
        for model in (Category, Product, ProductVariant, ProductBarcode, StockLevel, StockMovement, Supplier, Customer):
            self.assertFalse(model.objects.exists(), model.__name__)
