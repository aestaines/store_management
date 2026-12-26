from django.test import SimpleTestCase

from .action_registry import CATALOG, INVENTORY, action_for
from .route_action_registry import (
    CATALOG_ROUTES,
    INVENTORY_ROUTES,
    ROUTE_ACTIONS,
    action_for_route,
    build_route_index,
)


class RouteActionRegistryTests(SimpleTestCase):

    def test_inventory_route_count(self):
        self.assertEqual(len(INVENTORY_ROUTES), 11)

    def test_catalog_route_count(self):
        self.assertEqual(len(CATALOG_ROUTES), 17)

    def test_inventory_overview(self):
        self.assertEqual(
            action_for_route("inventory:overview", "GET"),
            action_for(INVENTORY, "stock", "view"),
        )

    def test_adjust_form_requires_adjust_contract(self):
        for method in ("GET", "HEAD", "POST"):
            self.assertEqual(
                action_for_route("inventory:adjust", method),
                action_for(INVENTORY, "stock", "adjust"),
            )

    def test_product_create(self):
        self.assertEqual(
            action_for_route("catalog:product_create", "POST"),
            action_for(CATALOG, "products", "create"),
        )

    def test_product_edit(self):
        self.assertEqual(
            action_for_route("catalog:product_edit", "POST"),
            action_for(CATALOG, "products", "update"),
        )

    def test_cleanup_confirmation_is_read_action(self):
        self.assertEqual(
            action_for_route("catalog:product_cleanup_confirm", "POST"),
            action_for(CATALOG, "cleanup", "view"),
        )

    def test_cleanup_execution_is_separate(self):
        self.assertEqual(
            action_for_route("catalog:product_cleanup_execute", "POST"),
            action_for(CATALOG, "cleanup", "execute"),
        )

    def test_cleanup_execution_has_no_get_mapping(self):
        self.assertIsNone(
            action_for_route("catalog:product_cleanup_execute", "GET")
        )

    def test_barcode_delete_has_no_get_mapping(self):
        self.assertIsNone(
            action_for_route("catalog:barcode_delete", "GET")
        )

    def test_export_and_print_are_separate(self):
        self.assertNotEqual(
            action_for_route("catalog:product_export", "GET"),
            action_for_route("catalog:product_export_pdf", "GET"),
        )

    def test_unknown_route(self):
        self.assertIsNone(
            action_for_route("unknown:index", "GET")
        )

    def test_unknown_method(self):
        self.assertIsNone(
            action_for_route("catalog:product_list", "DELETE")
        )

    def test_dynamic_routes_not_statically_mapped(self):
        for route in (
            "catalog:product_toggle",
            "catalog:product_bulk_status",
            "catalog:variant_toggle",
            "catalog:conversion_delete",
            "inventory:count_detail",
        ):
            self.assertIsNone(action_for_route(route, "POST"))

    def test_duplicate_route_rejected(self):
        entry = INVENTORY_ROUTES[0]

        with self.assertRaises(ValueError):
            build_route_index((entry, entry))

    def test_unknown_contract_rejected(self):
        with self.assertRaises(ValueError):
            build_route_index((
                ("test:index", ("GET",), INVENTORY, "stock", "unknown"),
            ))

    def test_invalid_method_rejected(self):
        with self.assertRaises(ValueError):
            build_route_index((
                ("test:index", ("TRACE",), INVENTORY, "stock", "view"),
            ))

    def test_registry_is_immutable(self):
        with self.assertRaises(TypeError):
            ROUTE_ACTIONS[("test:index", "GET")] = None

    def test_ambiguous_action_components_rejected(self):
        self.assertIsNone(
            action_for("aes.retail", "inventory.stock", "view")
        )

    def test_invalid_action_component_type(self):
        self.assertIsNone(
            action_for(INVENTORY, "stock", None)
        )
