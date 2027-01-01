from django.test import SimpleTestCase

from apps.core.action_registry import (
    BY_KEY as ACTIONS,
    CATALOG,
    INVENTORY,
)

from apps.core.page_registry import (
    BY_KEY as PAGES,
    page_for_route,
)

from apps.core.route_action_registry import ROUTE_ACTIONS

from apps.core.page_action_registry import (
    ACTIONS_BY_PAGE,
    PAGE_BY_ACTION,
    build_page_action_indexes,
    actions_for_page,
    page_for_action,
    is_page_action_bound,
)


class PageActionRegistryTests(SimpleTestCase):

    def test_all_registered_actions_are_bound(self):
        self.assertEqual(
            set(PAGE_BY_ACTION),
            set(ACTIONS),
        )

    def test_proof_actions_are_bound_only_to_verification(self):
        for code in ("view", "view_branch", "view_image", "approve", "reject"):
            self.assertEqual(PAGE_BY_ACTION[f"aes.retail.sales.payment_proofs.{code}"],
                             "sales.payment_verification")

    def test_expected_page_count(self):
        self.assertEqual(len(ACTIONS_BY_PAGE), 54)

    def test_inventory_action_count(self):
        self.assertEqual(
            sum(
                key.startswith(INVENTORY + ".")
                for key in PAGE_BY_ACTION
            ),
            22,
        )

    def test_catalog_action_count(self):
        self.assertEqual(
            sum(
                key.startswith(CATALOG + ".")
                for key in PAGE_BY_ACTION
            ),
            49,
        )

    def test_all_bound_pages_are_registered(self):
        self.assertTrue(
            set(ACTIONS_BY_PAGE) <= set(PAGES)
        )

    def test_all_bindings_match_page_module(self):
        for key, page_key in PAGE_BY_ACTION.items():
            with self.subTest(action=key):
                self.assertEqual(
                    ACTIONS[key].module,
                    PAGES[page_key].module,
                )

    def test_stock_view_binding(self):
        self.assertTrue(
            is_page_action_bound(
                "inventory.overview",
                f"{INVENTORY}.stock.view",
            )
        )

    def test_stock_adjustment_binding(self):
        self.assertTrue(
            is_page_action_bound(
                "inventory.adjustments",
                f"{INVENTORY}.stock.adjust",
            )
        )

    def test_stock_view_page_cannot_authorize_adjustment(self):
        self.assertFalse(
            is_page_action_bound(
                "inventory.overview",
                f"{INVENTORY}.stock.adjust",
            )
        )

    def test_same_module_unrelated_page_denied(self):
        self.assertFalse(
            is_page_action_bound(
                "inventory.overview",
                f"{INVENTORY}.transfers.create",
            )
        )

    def test_cross_module_binding_denied(self):
        self.assertFalse(
            is_page_action_bound(
                "catalog.products",
                f"{INVENTORY}.stock.view",
            )
        )

    def test_product_cleanup_is_separate(self):
        for action in ("view", "execute"):
            key = f"{CATALOG}.cleanup.{action}"

            self.assertEqual(
                page_for_action(key),
                "catalog.product_cleanup",
            )

            self.assertFalse(
                is_page_action_bound(
                    "catalog.products",
                    key,
                )
            )

    def test_stock_count_apply_and_update_bound(self):
        for action in ("update", "apply"):
            self.assertTrue(
                is_page_action_bound(
                    "inventory.counts",
                    f"{INVENTORY}.counts.{action}",
                )
            )

    def test_cost_permissions_bound_to_products(self):
        for action in ("view_cost", "update_cost"):
            self.assertTrue(
                is_page_action_bound(
                    "catalog.products",
                    f"{CATALOG}.products.{action}",
                )
            )

    def test_unknown_page_has_no_actions(self):
        self.assertEqual(
            actions_for_page("unknown.page"),
            frozenset(),
        )

    def test_unknown_action_has_no_page(self):
        self.assertIsNone(
            page_for_action("unknown.action")
        )

    def test_unmapped_dashboard_has_no_actions(self):
        self.assertEqual(
            actions_for_page("dashboard.home"),
            frozenset(),
        )

    def test_invalid_input_fails_closed(self):
        for value in (None, [], {}, 123, True):
            with self.subTest(value=value):
                self.assertEqual(
                    actions_for_page(value),
                    frozenset(),
                )

                self.assertIsNone(
                    page_for_action(value)
                )

                self.assertFalse(
                    is_page_action_bound(
                        value,
                        value,
                    )
                )

    def test_unknown_page_rejected(self):
        with self.assertRaises(ValueError):
            build_page_action_indexes((
                (
                    "unknown.page",
                    INVENTORY,
                    "stock",
                    ("view",),
                ),
            ))

    def test_module_mismatch_rejected(self):
        with self.assertRaises(ValueError):
            build_page_action_indexes((
                (
                    "catalog.products",
                    INVENTORY,
                    "stock",
                    ("view",),
                ),
            ))

    def test_unknown_action_rejected(self):
        with self.assertRaises(ValueError):
            build_page_action_indexes((
                (
                    "inventory.overview",
                    INVENTORY,
                    "stock",
                    ("unknown",),
                ),
            ))

    def test_empty_binding_rejected(self):
        with self.assertRaises(ValueError):
            build_page_action_indexes((
                (
                    "inventory.overview",
                    INVENTORY,
                    "stock",
                    (),
                ),
            ))

    def test_duplicate_action_rejected(self):
        binding = (
            "inventory.overview",
            INVENTORY,
            "stock",
            ("view",),
        )

        with self.assertRaises(ValueError):
            build_page_action_indexes(
                (binding, binding)
            )

    def test_action_cannot_bind_to_multiple_pages(self):
        with self.assertRaises(ValueError):
            build_page_action_indexes((
                (
                    "inventory.overview",
                    INVENTORY,
                    "stock",
                    ("view",),
                ),
                (
                    "inventory.adjustments",
                    INVENTORY,
                    "stock",
                    ("view",),
                ),
            ))

    def test_indexes_are_immutable(self):
        with self.assertRaises(TypeError):
            PAGE_BY_ACTION["invalid"] = "invalid"

        with self.assertRaises(TypeError):
            ACTIONS_BY_PAGE["invalid"] = frozenset()

    def test_page_action_sets_are_immutable(self):
        self.assertIsInstance(
            actions_for_page("catalog.products"),
            frozenset,
        )

    def test_static_routes_match_bound_pages(self):
        for (route, method), contract in ROUTE_ACTIONS.items():
            with self.subTest(
                route=route,
                method=method,
            ):
                page = page_for_route(route)

                self.assertIsNotNone(page)

                self.assertTrue(
                    is_page_action_bound(
                        page.key,
                        contract.key,
                    )
                )

    def test_reverse_indexes_are_consistent(self):
        for page, keys in ACTIONS_BY_PAGE.items():
            for key in keys:
                with self.subTest(
                    page=page,
                    action=key,
                ):
                    self.assertEqual(
                        PAGE_BY_ACTION[key],
                        page,
                    )
