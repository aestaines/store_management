from django.test import SimpleTestCase

from .action_registry import (
    ActionContract,
    BY_KEY,
    INVENTORY,
    INVENTORY_ACTIONS,
    action_for,
    build_action_index,
)


class ActionRegistryTests(SimpleTestCase):

    def test_inventory_contract_count(self):
        self.assertEqual(len(INVENTORY_ACTIONS), 9)

    def test_all_contracts_are_unique(self):
        self.assertEqual(len(BY_KEY), len(INVENTORY_ACTIONS))

    def test_exact_action_lookup(self):
        contract = action_for(INVENTORY, "stock", "adjust")

        self.assertIsNotNone(contract)
        self.assertEqual(
            contract.key,
            "aes.retail.inventory.stock.adjust",
        )

    def test_unknown_module_returns_none(self):
        self.assertIsNone(
            action_for("unknown.module", "stock", "view")
        )

    def test_unknown_resource_returns_none(self):
        self.assertIsNone(
            action_for(INVENTORY, "unknown", "view")
        )

    def test_unknown_action_returns_none(self):
        self.assertIsNone(
            action_for(INVENTORY, "stock", "delete")
        )

    def test_view_and_adjust_are_independent(self):
        view = action_for(INVENTORY, "stock", "view")
        adjust = action_for(INVENTORY, "stock", "adjust")

        self.assertNotEqual(view.key, adjust.key)

    def test_export_is_independent_of_view(self):
        view = action_for(INVENTORY, "expiry", "view")
        export = action_for(INVENTORY, "expiry", "export")

        self.assertNotEqual(view.key, export.key)

    def test_duplicate_contract_rejected(self):
        contract = INVENTORY_ACTIONS[0]

        with self.assertRaises(ValueError):
            build_action_index((contract, contract))

    def test_incomplete_contract_rejected(self):
        contract = ActionContract(
            INVENTORY, "", "view", "Invalid resource"
        )

        with self.assertRaises(ValueError):
            build_action_index((contract,))

    def test_registry_is_read_only(self):
        with self.assertRaises(TypeError):
            BY_KEY["invalid"] = INVENTORY_ACTIONS[0]
