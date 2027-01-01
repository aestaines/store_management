"""Coverage for the additive product ownership migration, not access control."""
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase

from apps.core.factories import make_product
from .migration_targets import historical_targets
from apps.stores.models import BusinessEntity


class ProductOwnershipTests(TestCase):
    def test_only_explicitly_owned_products_appear_on_the_business_relation(self):
        first = BusinessEntity.objects.create(code="FIRST", registered_name="First")
        second = BusinessEntity.objects.create(code="SECOND", registered_name="Second")
        one = make_product("First product").product
        two = make_product("Second product").product
        legacy = make_product("Legacy product").product
        for product, entity in ((one, first), (two, second)):
            product.business_entity = entity
            product.save(update_fields=["business_entity"])

        self.assertEqual(list(first.catalog_products.all()), [one])
        self.assertEqual(list(second.catalog_products.all()), [two])
        legacy.refresh_from_db()
        self.assertIsNone(legacy.business_entity_id)

    def test_deleting_a_business_does_not_remove_its_product(self):
        business = BusinessEntity.objects.create(code="OWNED", registered_name="Owned")
        product = make_product("Owned product").product
        product.business_entity = business
        product.save(update_fields=["business_entity"])

        with self.assertRaises(ProtectedError):
            business.delete()
        product.refresh_from_db()
        self.assertEqual(product.business_entity_id, business.pk)


class ProductOwnershipMigrationTests(TransactionTestCase):
    def test_populated_catalog_upgrades_without_assigning_legacy_products(self):
        executor = MigrationExecutor(connection)
        original = executor.loader.graph.leaf_nodes()
        before = ("catalog", "0002_product_is_bnpc_5_eligible_and_more")
        after = ("catalog", "0003_product_business_entity")
        # Roll back dependent migrations as well as the catalog.
        previous = historical_targets(executor.loader.graph, [before])
        target = historical_targets(executor.loader.graph, [after])
        try:
            executor.migrate(previous)
            historical = executor.loader.project_state([node for node in previous if node[1]]).apps
            Entity = historical.get_model("stores", "BusinessEntity")
            Entity.objects.create(code="BUSINESS1", registered_name="Business One")
            Entity.objects.create(code="BUSINESS2", registered_name="Business Two")
            Category = historical.get_model("catalog", "Category")
            Unit = historical.get_model("catalog", "UnitOfMeasurement")
            Product = historical.get_model("catalog", "Product")
            Variant = historical.get_model("catalog", "ProductVariant")
            Barcode = historical.get_model("catalog", "ProductBarcode")

            category = Category.objects.create(code="FOOD", name="Food")
            unit = Unit.objects.create(abbreviation="pc", name="Piece")
            product = Product.objects.create(name="Legacy", category=category, base_unit=unit)
            variant = Variant.objects.create(
                product=product, sku="LEGACY-1", is_default=True, selling_price="15.00",
            )
            Barcode.objects.create(variant=variant, code="4800000000011", is_primary=True)
            prior_rows = {
                model._meta.label: list(model.objects.order_by("pk").values())
                for model in (Entity, Category, Unit, Product, Variant, Barcode)
            }
            upgrade = MigrationExecutor(connection)
            upgrade.migrate(target)
            current = upgrade.loader.project_state([node for node in target if node[1]]).apps
            for label, expected in prior_rows.items():
                with self.subTest(model=label):
                    if label == "catalog.Product":
                        expected = [dict(row, business_entity_id=None) for row in expected]
                    self.assertEqual(
                        list(current.get_model(label).objects.order_by("pk").values()), expected,
                    )
        finally:
            MigrationExecutor(connection).migrate(original)
