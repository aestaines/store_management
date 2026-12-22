from importlib import import_module
from types import SimpleNamespace

from django.apps import apps
from django.db import connection
from django.test import TestCase

from apps.catalog.models import Category, Product, UnitOfMeasurement
from apps.stores.models import BusinessEntity


copy_references = import_module(
    "apps.catalog.migrations.0007_copy_product_references"
).copy_references


class ReferenceMigrationTests(TestCase):
    def test_shared_references_copied_without_changing_product_ids(self):
        a = BusinessEntity.objects.create(code="MIGA", registered_name="Migration A")
        b = BusinessEntity.objects.create(code="MIGB", registered_name="Migration B")
        category = Category.objects.create(name="Shared", code="SHR")
        unit = UnitOfMeasurement.objects.create(name="Shared piece", abbreviation="SP")
        first = Product.objects.create(name="First", business_entity=a,
                                       category=category, base_unit=unit)
        second = Product.objects.create(name="Second", business_entity=b,
                                        category=category, base_unit=unit)
        copy_references(apps, SimpleNamespace(connection=connection))
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.category.business_entity_id, a.pk)
        self.assertEqual(second.category.business_entity_id, b.pk)
        self.assertEqual(first.base_unit.business_entity_id, a.pk)
        self.assertEqual(second.base_unit.business_entity_id, b.pk)
        self.assertNotEqual(first.category_id, second.category_id)
        self.assertNotEqual(first.base_unit_id, second.base_unit_id)
        self.assertTrue(Category.objects.filter(pk=category.pk, business_entity=None).exists())
        self.assertTrue(UnitOfMeasurement.objects.filter(pk=unit.pk, business_entity=None).exists())
        before = Category.objects.count(), UnitOfMeasurement.objects.count()
        copy_references(apps, SimpleNamespace(connection=connection))
        self.assertEqual(before, (Category.objects.count(), UnitOfMeasurement.objects.count()))
