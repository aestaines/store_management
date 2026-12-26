from django.test import SimpleTestCase

from .action_registry import INVENTORY, action_for
from .dynamic_action_registry import resolve_stock_count_actions
from .route_action_registry import action_for_route


class StockCountActionRegistryTests(SimpleTestCase):

    def test_save_requires_update(self):
        self.assertEqual(
            resolve_stock_count_actions("save", is_open=True),
            (action_for(INVENTORY, "counts", "update"),),
        )

    def test_apply_requires_update_and_apply(self):
        self.assertEqual(
            resolve_stock_count_actions("apply", is_open=True),
            (
                action_for(INVENTORY, "counts", "update"),
                action_for(INVENTORY, "counts", "apply"),
            ),
        )

    def test_cancel_requires_cancel(self):
        self.assertEqual(
            resolve_stock_count_actions("cancel", is_open=True),
            (action_for(INVENTORY, "counts", "cancel"),),
        )

    def test_closed_count_rejects_all_mutations(self):
        for operation in ("save", "apply", "cancel"):
            with self.subTest(operation=operation):
                self.assertIsNone(
                    resolve_stock_count_actions(
                        operation, is_open=False
                    )
                )

    def test_invalid_record_state(self):
        for state in (None, 1, 0, "open", [], {}):
            with self.subTest(state=state):
                self.assertIsNone(
                    resolve_stock_count_actions(
                        "apply", is_open=state
                    )
                )

    def test_invalid_operations(self):
        for operation in (
            None, "", "delete", "approve",
            "APPLY", "manage", [], {},
        ):
            with self.subTest(operation=operation):
                self.assertIsNone(
                    resolve_stock_count_actions(
                        operation, is_open=True
                    )
                )

    def test_stock_count_view_remains_independent(self):
        self.assertEqual(
            action_for_route("inventory:count_detail", "GET"),
            action_for(INVENTORY, "counts", "view"),
        )

    def test_no_static_post_fallback(self):
        self.assertIsNone(
            action_for_route("inventory:count_detail", "POST")
        )

    def test_all_stock_count_contracts_are_independent(self):
        actions = ("view", "create", "update", "apply", "cancel")
        contracts = [
            action_for(INVENTORY, "counts", action)
            for action in actions
        ]

        self.assertTrue(all(contracts))
        self.assertEqual(len(set(contracts)), 5)
