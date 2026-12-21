from django.db import models
from django.test import SimpleTestCase

from apps.catalog.models import Product
from apps.stores.models import BusinessEntity


class ProductTenantOwnershipTests(SimpleTestCase):
    def test_ownership_relationship(self):
        field = Product._meta.get_field("business_entity")
        self.assertIs(field.remote_field.model, BusinessEntity)
        self.assertIs(field.remote_field.on_delete, models.PROTECT)
        self.assertEqual(field.remote_field.related_name, "catalog_products")

    def test_transitional_unassigned_products_are_supported(self):
        field = Product._meta.get_field("business_entity")
        self.assertTrue(field.null)
        self.assertIsNone(Product().business_entity_id)

    def test_explicit_business_assignment(self):
        business = BusinessEntity(pk=42, code="DEMO", registered_name="Demo")
        product = Product(business_entity=business)
        self.assertEqual(product.business_entity_id, 42)
