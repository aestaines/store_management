from django.test import SimpleTestCase

from .action_registry import CATALOG, action_for
from .dynamic_action_registry import (
    resolve_toggle_action,
    resolve_bulk_product_action,
    resolve_conversion_delete_action,
)
from .route_action_registry import action_for_route


class DynamicActionRegistryTests(SimpleTestCase):

    def test_active_product_requires_deactivate(self):
        self.assertEqual(
            resolve_toggle_action(
                "catalog:product_toggle", is_active=True
            ),
            action_for(CATALOG, "products", "deactivate"),
        )

    def test_inactive_product_requires_activate(self):
        self.assertEqual(
            resolve_toggle_action(
                "catalog:product_toggle", is_active=False
            ),
            action_for(CATALOG, "products", "activate"),
        )

    def test_active_variant_requires_deactivate(self):
        self.assertEqual(
            resolve_toggle_action(
                "catalog:variant_toggle", is_active=True
            ),
            action_for(CATALOG, "variants", "deactivate"),
        )

    def test_inactive_variant_requires_activate(self):
        self.assertEqual(
            resolve_toggle_action(
                "catalog:variant_toggle", is_active=False
            ),
            action_for(CATALOG, "variants", "activate"),
        )

    def test_unknown_toggle_route(self):
        self.assertIsNone(
            resolve_toggle_action(
                "catalog:unknown", is_active=True
            )
        )

    def test_invalid_toggle_route_type(self):
        self.assertIsNone(
            resolve_toggle_action(None, is_active=True)
        )

    def test_invalid_record_state(self):
        for state in (None, 0, 1, "true", "false", [], {}):
            with self.subTest(state=state):
                self.assertIsNone(
                    resolve_toggle_action(
                        "catalog:product_toggle",
                        is_active=state,
                    )
                )

    def test_bulk_archive(self):
        self.assertEqual(
            resolve_bulk_product_action("archive"),
            action_for(CATALOG, "products", "bulk_deactivate"),
        )

    def test_bulk_restore(self):
        self.assertEqual(
            resolve_bulk_product_action("restore"),
            action_for(CATALOG, "products", "bulk_activate"),
        )

    def test_invalid_bulk_operations(self):
        for operation in (
            None, "", "delete", "ARCHIVE", "activate",
            "manage", [], {},
        ):
            with self.subTest(operation=operation):
                self.assertIsNone(
                    resolve_bulk_product_action(operation)
                )

    def test_bulk_and_single_actions_are_independent(self):
        self.assertNotEqual(
            resolve_bulk_product_action("archive"),
            resolve_toggle_action(
                "catalog:product_toggle", is_active=True
            ),
        )

    def test_product_conversion_delete(self):
        self.assertEqual(
            resolve_conversion_delete_action(
                product_specific=True
            ),
            action_for(
                CATALOG, "product_conversions", "delete"
            ),
        )

    def test_shared_conversion_is_not_resolved(self):
        self.assertIsNone(
            resolve_conversion_delete_action(
                product_specific=False
            )
        )

    def test_invalid_conversion_scope(self):
        for value in (None, 1, "true", [], {}):
            with self.subTest(value=value):
                self.assertIsNone(
                    resolve_conversion_delete_action(
                        product_specific=value
                    )
                )

    def test_dynamic_routes_have_no_static_post_fallback(self):
        for route in (
            "catalog:product_toggle",
            "catalog:variant_toggle",
            "catalog:product_bulk_status",
            "catalog:conversion_delete",
        ):
            with self.subTest(route=route):
                self.assertIsNone(
                    action_for_route(route, "POST")
                )
