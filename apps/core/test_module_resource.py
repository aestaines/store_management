from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from .models import MenuItem, ModuleResource, RegisteredModule


class ModuleResourceTests(TestCase):
    def setUp(self):
        self.catalog, self.inventory = [
            RegisteredModule.objects.create(key=f"test.retail.{key}", plugin="test.retail", definition={})
            for key in ("catalog", "inventory")
        ]
        self.products = self.catalog.resources.create(code="products", name="Products")

    def test_code_is_unique_within_module(self):
        self.inventory.resources.create(code="products", name="Stock")
        with self.assertRaises(ValidationError):
            self.catalog.resources.create(code="products", name="Duplicate")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ModuleResource.objects.bulk_create([
                ModuleResource(module=self.catalog, code="products", name="Duplicate"),
            ])

    def test_rejects_invalid_identifiers(self):
        for code in ("", "Product", "product.cost", "4items", "a b"):
            with self.subTest(code=code), self.assertRaises(ValidationError):
                self.catalog.resources.create(code=code, name="Invalid")

    def test_registration_identity_is_stable(self):
        for field, value in (("code", "other"), ("module", self.inventory)):
            self.products.refresh_from_db()
            setattr(self.products, field, value)
            with self.assertRaises(ValidationError):
                self.products.save()
        self.products.refresh_from_db()
        self.assertEqual(str(self.products), "test.retail.catalog.products")

    def test_display_changes_and_menu_moves_are_independent(self):
        self.assertFalse(MenuItem.objects.filter(module=self.catalog).exists())
        page = MenuItem.objects.create(code="products", name="Products", menu_type="page",
                                       route_name="catalog:product_list", module=self.catalog)
        page.parent = MenuItem.objects.create(code="group", name="Group", menu_type="group")
        page.save()
        self.products.refresh_from_db()
        self.assertEqual(str(self.products), "test.retail.catalog.products")
        self.products.name = "Merchandise"
        self.products.is_active = False
        self.products.sort_order = 10
        self.products.save()
        self.catalog.resources.create(code="variants", name="Variants")
        self.assertEqual(list(self.catalog.resources.values_list("name", flat=True)),
                         ["Variants", "Merchandise"])
        page.refresh_from_db()
        self.assertEqual(page.name, "Products")
        self.assertTrue(page.is_active)

    def test_referenced_module_is_protected(self):
        with self.assertRaises(ProtectedError):
            self.catalog.delete()
        self.assertEqual(ModuleResource._meta.default_permissions, ())
