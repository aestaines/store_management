from django.test import TestCase

from apps.catalog.models import Category, Product, ProductBarcode, ProductVariant, UnitOfMeasurement
from apps.catalog.services import find_variant_by_code, search_variants
from apps.stores.models import BusinessEntity


class TenantLookupTests(TestCase):
    def setUp(self):
        self.a = BusinessEntity.objects.create(code="LOOKA", registered_name="Lookup A")
        self.b = BusinessEntity.objects.create(code="LOOKB", registered_name="Lookup B")
        category = Category.objects.create(name="Lookup category", code="LOOK")
        unit = UnitOfMeasurement.objects.create(name="Lookup piece", abbreviation="lpc")
        self.variants = []
        for index, business in enumerate((self.a, self.b)):
            product = Product.objects.create(
                name="Lookup sample", category=category, base_unit=unit,
                business_entity=business,
            )
            variant = ProductVariant.objects.create(
                product=product, sku=f"LOOK-{index}", selling_price=10,
            )
            ProductBarcode.objects.create(variant=variant, code=f"LOOKBAR-{index}")
            self.variants.append(variant)

    def test_barcode_and_sku_are_scoped(self):
        self.assertEqual(find_variant_by_code("LOOKBAR-0", business_entity=self.a), self.variants[0])
        self.assertIsNone(find_variant_by_code("LOOKBAR-1", business_entity=self.a))
        self.assertIsNone(find_variant_by_code("LOOK-1", business_entity=self.a))

    def test_search_is_scoped(self):
        self.assertEqual(list(search_variants("Lookup sample", business_entity=self.a)), [self.variants[0]])
        self.assertEqual(list(search_variants("LOOKBAR-1", business_entity=self.a)), [])

    def test_unscoped_lookup_only_resolves_legacy_products(self):
        self.assertIsNone(find_variant_by_code("LOOKBAR-1"))
        self.assertIsNone(find_variant_by_code("LOOK-1"))
        self.assertEqual(list(search_variants("Lookup sample")), [])
        self.assertEqual(find_variant_by_code("LOOKBAR-1", business_entity=self.b), self.variants[1])

        legacy = self.variants[0]
        legacy.product.business_entity = None
        legacy.product.save(update_fields=["business_entity"])
        self.assertEqual(find_variant_by_code("LOOKBAR-0"), legacy)
        self.assertEqual(find_variant_by_code("LOOK-0"), legacy)
        self.assertEqual(list(search_variants("Lookup sample")), [legacy])
