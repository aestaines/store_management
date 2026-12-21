from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from .models import MenuItem, RegisteredModule


class MenuItemTests(TestCase):
    def setUp(self):
        self.group = MenuItem.objects.create(code="catalog", name="Catalog", menu_type="group")

    def page(self, **fields):
        options = dict(code="products", name="Products", parent=self.group,
                       menu_type="page", route_name="catalog:product_list")
        return MenuItem.objects.create(**{**options, **fields})

    def test_standalone_page_and_nested_groups(self):
        home = self.page(code="home", name="Dashboard", parent=None, route_name="dashboard:index")
        nested = MenuItem.objects.create(code="stock", name="Stock", parent=self.group, menu_type="group")
        self.assertIsNone(home.parent_id)
        self.assertEqual(self.page(parent=nested).parent.parent, self.group)

    def test_order_and_hidden_entries(self):
        self.page(code="z", sort_order=1)
        self.page(code="b", sort_order=2, is_visible=False)
        self.page(code="a", sort_order=2, is_active=False)
        self.assertEqual(list(self.group.children.values_list("code", flat=True)), ["z", "a", "b"])

    def test_invalid_destinations(self):
        for route in ("", "https://example.com", "catalog:product_cleanup_execute", "unknown:index"):
            with self.subTest(route=route), self.assertRaises(ValidationError):
                self.page(route_name=route)
        with self.assertRaises(ValidationError):
            self.page(menu_type="group")

    def test_database_route_constraint(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            MenuItem.objects.filter(pk=self.group.pk).update(route_name="dashboard:index")

    def test_cycle_rejected(self):
        child = MenuItem.objects.create(code="sub", name="Sub", menu_type="group", parent=self.group)
        for parent in (self.group, child):
            self.group.parent = parent
            with self.assertRaises(ValidationError):
                self.group.save()
        self.group.refresh_from_db()
        self.assertIsNone(self.group.parent_id)

    def test_pages_cannot_have_children(self):
        page = self.page()
        with self.assertRaises(ValidationError):
            self.page(code="second", parent=page)
        self.group.menu_type = "page"
        self.group.route_name = "dashboard:index"
        with self.assertRaises(ValidationError):
            self.group.save()

    def test_duplicate_codes_and_protected_references(self):
        module = RegisteredModule.objects.create(key="menu.test", plugin="test", definition={})
        self.page(module=module)
        with self.assertRaises(ValidationError):
            self.page()
        for obj in (self.group, module):
            with self.assertRaises(ProtectedError):
                obj.delete()
