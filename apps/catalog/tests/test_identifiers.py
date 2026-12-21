from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.catalog.models import Product, ProductBarcode, ProductVariant
from apps.catalog.services import find_variant_by_code, generate_internal_barcode, generate_sku
from apps.core.factories import make_product
from apps.stores.models import BusinessEntity
from apps.suppliers.forms import SupplierForm
from apps.suppliers.models import Supplier


class IdentifierTests(TestCase):
    def setUp(self):
        self.a = BusinessEntity.objects.create(code="A", registered_name="Alpha")
        self.b = BusinessEntity.objects.create(code="B", registered_name="Bravo")

    def create(self, owner):
        item = make_product(business_entity=owner)
        item.sku = "COMMON"
        item.save()
        ProductBarcode.objects.create(variant=item, code="123456")
        return item

    def test_scans_resolve_within_business_and_legacy_group(self):
        for owner in (self.a, self.b, None):
            self.create(owner)
        for owner in (self.a, self.b, None):
            for code in ("common", "123456"):
                item = find_variant_by_code(code, business_entity=owner)
                self.assertEqual(item.product.business_entity, owner)

    def test_database_rejects_duplicate_codes_including_unassigned(self):
        for owner in (self.a, None):
            self.create(owner)
            other = make_product(business_entity=owner)
            with self.assertRaises(IntegrityError), transaction.atomic():
                ProductVariant.objects.filter(pk=other.pk).update(sku="COMMON")
            with self.assertRaises(IntegrityError), transaction.atomic():
                ProductBarcode.objects.create(variant=other, code="123456")

    def test_move_refreshes_keys_and_collision_rolls_back(self):
        item = self.create(None)
        Product.objects.filter(pk=item.product_id).update(business_entity=self.a)
        item.refresh_from_db()
        self.assertEqual(item.business_key, self.a.pk)
        self.assertEqual(item.barcodes.get().business_key, self.a.pk)
        self.create(self.b)
        product = item.product
        product.business_entity = self.b
        with self.assertRaises(IntegrityError):
            product.save(update_fields=["business_entity"])
        product.refresh_from_db()
        self.assertEqual(product.business_entity, self.a)

    def test_generator_sequences_are_local(self):
        before = (generate_sku(business_entity_id=self.b.pk), generate_internal_barcode(business_entity_id=self.b.pk))
        item = self.create(self.a)
        ProductBarcode.objects.create(variant=item, code=before[1])
        self.assertEqual(generate_sku(business_entity_id=self.b.pk), before[0])
        self.assertEqual(generate_internal_barcode(business_entity_id=self.b.pk), before[1])

    def test_supplier_name_validation_and_database_uniqueness(self):
        data = {"name": "Shared name", "payment_terms": "cod", "is_active": "on"}
        for owner in (self.a, self.b, None):
            form = SupplierForm(data, instance=Supplier(business_entity=owner))
            self.assertTrue(form.is_valid(), form.errors)
            form.save()
            duplicate = SupplierForm(data, instance=Supplier(business_entity=owner))
            self.assertIn("name", duplicate.errors)
            with self.assertRaises(IntegrityError), transaction.atomic():
                Supplier.objects.create(business_entity=owner, name=data["name"])
