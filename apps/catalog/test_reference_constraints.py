from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.stores.models import BusinessEntity
from .models import Category, Brand, UnitOfMeasurement


class ReferenceConstraintTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a = BusinessEntity.objects.create(code="REFA", registered_name="Reference A")
        cls.b = BusinessEntity.objects.create(code="REFB", registered_name="Reference B")

    def test_identical_references_across_businesses(self):
        for model, fields in (
            (Category, {"name": "Beverages", "code": "BEV"}),
            (Brand, {"name": "Example"}),
            (UnitOfMeasurement, {"name": "Piece", "abbreviation": "PC"}),
        ):
            with self.subTest(model=model.__name__):
                model.objects.create(business_entity=self.a, **fields)
                model.objects.create(business_entity=self.b, **fields)
                self.assertEqual(model.objects.filter(**fields).count(), 2)

    def test_duplicate_references_within_business_rejected(self):
        for model, fields in (
            (Category, {"name": "Beverages", "code": "BEV"}),
            (Brand, {"name": "Example"}),
            (UnitOfMeasurement, {"name": "Piece", "abbreviation": "PC"}),
        ):
            with self.subTest(model=model.__name__):
                model.objects.create(business_entity=self.a, **fields)
                with self.assertRaises(IntegrityError), transaction.atomic():
                    model.objects.create(business_entity=self.a, **fields)
