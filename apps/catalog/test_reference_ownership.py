from types import SimpleNamespace as Row

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from .reference_ownership import validate_product_references, validate_conversion_references


class ReferenceOwnershipTests(SimpleTestCase):
    def product(self):
        return Row(business_entity_id=1, category_id=10,
                   category=Row(business_entity_id=1),
                   brand_id=None, base_unit_id=20,
                   base_unit=Row(business_entity_id=1),
                   purchase_unit_id=None, selling_unit_id=None,
                   subcategory_id=None)

    def test_owned_references_allowed(self):
        validate_product_references(self.product())

    def test_cross_tenant_category_denied(self):
        product = self.product()
        product.category.business_entity_id = 2
        with self.assertRaises(ValidationError) as exc:
            validate_product_references(product)
        self.assertIn("category", exc.exception.message_dict)

    def test_unowned_unit_denied_for_owned_product(self):
        product = self.product()
        product.base_unit.business_entity_id = None
        with self.assertRaises(ValidationError):
            validate_product_references(product)

    def test_wrong_subcategory_denied(self):
        product = self.product()
        product.subcategory_id = 30
        product.subcategory = Row(category_id=11)
        with self.assertRaises(ValidationError):
            validate_product_references(product)

    def test_conversion_cross_tenant_denied(self):
        conversion = Row(from_unit_id=1, to_unit_id=2, product_id=None,
                         from_unit=Row(business_entity_id=1),
                         to_unit=Row(business_entity_id=2))
        with self.assertRaises(ValidationError):
            validate_conversion_references(conversion)

    def test_conversion_product_mismatch_denied(self):
        conversion = Row(from_unit_id=1, to_unit_id=2, product_id=3,
                         from_unit=Row(business_entity_id=1),
                         to_unit=Row(business_entity_id=1),
                         product=Row(business_entity_id=2))
        with self.assertRaises(ValidationError):
            validate_conversion_references(conversion)
