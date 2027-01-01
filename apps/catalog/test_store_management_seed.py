from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, override_settings, skipUnlessDBFeature

from apps.catalog.ean import is_valid_ean13
from apps.catalog.models import Category, Product, ProductBarcode, ProductVariant, UnitConversion
from apps.core.factories import make_store
from apps.expenses.models import ExpenseCategory, Expense
from apps.inventory import services as stock
from apps.inventory.models import StockMovement, Batch
from apps.promotions.models import Promotion
from apps.purchases.models import PurchaseOrder
from apps.stores.models import BusinessEntity
from apps.suppliers.models import Supplier


@override_settings(DEBUG=True, APP_ENV="test")
@skipUnlessDBFeature("has_select_for_update")
class StoreManagementSeedTests(TestCase):
    def setUp(self):
        self.business = BusinessEntity.objects.create(code="MART", registered_name="Demo store")
        self.branch, self.wh = make_store("MAIN", business_entity=self.business)
        self.other = BusinessEntity.objects.create(code="OTHER", registered_name="Another store")
        self.remote, _ = make_store("REMOTE", business_entity=self.other)
        self.enterContext(patch.dict(connection.settings_dict, HOST="localhost"))

    def seed(self, *args, count=2, code="MART", branch="MAIN"):
        out = StringIO()
        call_command("seed_store_management", "--business-code", code, "--store-code", branch,
                     "--database-name", str(connection.settings_dict["NAME"]), "--products", str(count),
                     *args, stdout=out)
        return out.getvalue()

    def test_full_seed_then_repeat_after_consumption(self):
        self.assertIn("Preview only", self.seed(count=1000))
        self.assertFalse(Category.objects.exists())
        self.assertFalse(Product.objects.exists())
        self.seed("--apply", count=1000)
        self.assertEqual(Category.objects.filter(business_entity=self.business).count(), 16)
        self.assertEqual(UnitConversion.objects.filter(product=None).count(), 3)
        codes = list(ProductBarcode.objects.values_list("code", flat=True))
        self.assertEqual(len(set(codes)), 1000)
        self.assertTrue(all(is_valid_ean13(code) for code in codes))
        self.assertTrue(Batch.objects.exists())
        self.assertEqual(StockMovement.objects.filter(warehouse=self.wh).count(), 1000)
        item = ProductVariant.objects.get(sku="SM-0001")
        stock.post_movement(warehouse=self.wh, variant=item, quantity=-2,
                            movement_type=StockMovement.Type.ADJUSTMENT)
        self.assertIn("retained 1000", self.seed("--apply", count=1000))
        self.assertEqual(stock.on_hand(item, self.wh), 22)
        self.assertEqual(StockMovement.objects.count(), 1001)
        self.assertTrue(PurchaseOrder.objects.get().is_draft)
        self.assertGreater(PurchaseOrder.objects.get().total, 0)
        self.assertFalse(Promotion.objects.get().is_active)
        self.assertFalse(Expense.objects.exists())

    def test_cross_business_and_optional_expense(self):
        with self.assertRaises(CommandError):
            self.seed("--apply", branch="REMOTE")
        self.seed("--apply", branch="REMOTE", code="OTHER")
        ExpenseCategory.objects.create(name="Delivery", business_entity=self.other)
        ExpenseCategory.objects.create(name="Delivery", business_entity=self.business)
        for _ in range(2):
            self.seed("--apply", "--expense-category", "Delivery")
        self.assertEqual(Expense.objects.get().store, self.branch)
        self.assertEqual(Expense.objects.get().category.business_entity, self.business)
        self.assertEqual(Category.objects.filter(code="SMRICE").count(), 2)
        for p in Product.objects.all():
            self.assertEqual(p.category.business_entity, p.business_entity)
            self.assertEqual(p.base_unit.business_entity, p.business_entity)

    def test_failure_rolls_back_even_after_opening_stock(self):
        with patch("apps.catalog.management.commands.seed_store_management.examples",
                   side_effect=stock.StockError("failure")):
            with self.assertRaises(CommandError):
                self.seed("--apply")
        for model in (Category, Product, Supplier, StockMovement, UnitConversion):
            self.assertFalse(model.objects.exists())

    def test_unsafe_targets_and_collision_are_refused(self):
        with override_settings(DEBUG=False):
            with self.assertRaises(CommandError):
                self.seed("--apply")
        with self.assertRaises(CommandError):
            self.seed("--database-name", "wrong", "--apply")
        Category.objects.create(business_entity=self.business, code="SMRICE", name="Existing rice")
        with self.assertRaises(CommandError):
            self.seed("--apply")
        self.assertFalse(Product.objects.exists())
