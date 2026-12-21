from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from .models import MenuItem, RegisteredModule
from .navigation import NAVIGATION


class MenuRegistryTests(TestCase):
    def sync(self, *args):
        out = StringIO()
        call_command("sync_module_registry", "--menus", *args, stdout=out)
        return out.getvalue()

    def test_preview_then_install_on_empty_database(self):
        self.assertIn("Preview", self.sync())
        self.assertFalse(RegisteredModule.objects.exists())
        self.assertFalse(MenuItem.objects.exists())
        self.sync("--apply")
        pages = MenuItem.objects.filter(menu_type="page")
        routes = [item["url"] for entry in NAVIGATION for item in entry.get("items", [entry])]
        self.assertCountEqual(pages.values_list("route_name", flat=True), routes)
        self.assertEqual(MenuItem.objects.filter(menu_type="group").count(),
                         sum("section" in entry for entry in NAVIGATION))
        product = pages.get(route_name="catalog:product_list")
        self.assertEqual(product.parent.code, "group-catalog")
        self.assertEqual(product.module_id, "aes.retail.catalog")
        self.assertIsNone(pages.get(route_name="dashboard:index").parent_id)
        self.assertIn("Preview 0 menu addition(s)", self.sync())

    def test_repeat_preserves_placement_and_customizations(self):
        self.sync("--apply")
        item = MenuItem.objects.get(route_name="catalog:product_list")
        item.parent = MenuItem.objects.get(code="group-business")
        item.name = "My items"
        item.sort_order = 93
        item.is_active = item.is_visible = False
        item.icon = "fa-box"
        item.save()
        MenuItem.objects.create(code="custom", name="Other", menu_type="group")
        before = list(MenuItem.objects.values())
        result = self.sync("--apply")
        self.assertIn("Applied 0 menu addition(s)", result)
        self.assertIn("Unmanaged menu retained: custom", result)
        self.assertEqual(before, list(MenuItem.objects.values()))

    def test_conflict_at_end_rolls_back_modules_and_menus(self):
        MenuItem.objects.create(code="custom", name="Audit", menu_type="page", route_name="audit_logs:list")
        for args in ((), ("--apply",)):
            with self.assertRaisesMessage(CommandError, "already registered"):
                self.sync(*args)
            self.assertEqual(MenuItem.objects.count(), 1)
            self.assertFalse(RegisteredModule.objects.exists())

    def test_code_conflict_is_never_repurposed(self):
        MenuItem.objects.create(code="group-catalog", name="Help", menu_type="page",
                                route_name="inventory:overview")
        with self.assertRaisesMessage(CommandError, "Conflicting menu identity"):
            self.sync("--apply")
        self.assertEqual(MenuItem.objects.get().name, "Help")

    def test_invalid_destination_rolls_back(self):
        with patch("apps.core.menu_registry.NAVIGATION", [{"url": "missing:page"}]):
            with self.assertRaisesMessage(CommandError, "Unknown menu destination"):
                self.sync("--apply")
        self.assertFalse(RegisteredModule.objects.exists())

    def test_original_module_only_mode(self):
        call_command("sync_module_registry", "--apply", stdout=StringIO())
        self.assertTrue(RegisteredModule.objects.exists())
        self.assertFalse(MenuItem.objects.exists())
        with self.assertRaises(CommandError):
            self.sync("--manifest")
