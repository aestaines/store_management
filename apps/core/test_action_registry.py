from django.test import SimpleTestCase

from .action_registry import (
    ActionContract,
    CATALOG,
    CATALOG_ACTIONS,
    BY_KEY,
    INVENTORY,
    INVENTORY_ACTIONS,
    SALES_ACTIONS,
    POS_ACTIONS,
    CUSTOMER_ACTIONS, EXPENSE_ACTIONS, PROMOTION_ACTIONS, REPORT_ACTIONS, TREASURY_ACTIONS, TREASURY, OBLIGATION_ACTIONS, COMMERCE_ACTIONS, PREPARATION_ACTIONS, DELIVERY_ACTIONS,
    PURCHASING_ACTIONS,
    action_for,
    build_action_index,
)


class ActionRegistryTests(SimpleTestCase):

    def test_inventory_contract_count(self):
        self.assertEqual(len(INVENTORY_ACTIONS), 22)

    def test_all_contracts_are_unique(self):
        self.assertEqual(len(BY_KEY), len(INVENTORY_ACTIONS) + len(CATALOG_ACTIONS) + len(SALES_ACTIONS) + len(POS_ACTIONS) + len(PURCHASING_ACTIONS) + len(CUSTOMER_ACTIONS) + len(EXPENSE_ACTIONS) + len(PROMOTION_ACTIONS) + len(REPORT_ACTIONS) + len(TREASURY_ACTIONS) + len(OBLIGATION_ACTIONS) + len(COMMERCE_ACTIONS) + len(PREPARATION_ACTIONS) + len(DELIVERY_ACTIONS))

    def test_treasury_contracts(self):
        self.assertEqual(len(TREASURY_ACTIONS), 11)
        self.assertIsNotNone(action_for(TREASURY, "expenses", "pay_drawer"))
        self.assertIsNone(action_for(TREASURY, "expenses", "delete"))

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


class CatalogActionRegistryTests(SimpleTestCase):

    def test_catalog_contract_count(self):
        self.assertEqual(len(CATALOG_ACTIONS), 49)

    def test_sales_permissions_by_resource(self):
        expected = {
            "transactions": {"view", "view_branch", "receipt_view", "receipt_branch", "reprint", "invoice_pdf", "print_history"},
            "returns": {"view", "view_branch", "request", "approve"},
            "kitchen": {"view", "prepare", "claim"},
            "held": {"view", "view_branch", "hold", "resume", "discard"},
            "regulatory": {"view", "prepare", "verify", "reject", "draft_series"},
            "invoice_series": {"view"},
            "payment_proofs": {"view", "view_branch", "view_image", "approve", "reject"},
        }
        self.assertEqual({(c.resource, c.action) for c in SALES_ACTIONS},
                         {(resource, action) for resource, actions in expected.items() for action in actions})

    def test_catalog_contracts_are_unique(self):
        keys = {contract.key for contract in CATALOG_ACTIONS}
        self.assertEqual(len(keys), len(CATALOG_ACTIONS))

    def test_product_view_and_update_are_independent(self):
        self.assertNotEqual(
            action_for(CATALOG, "products", "view").key,
            action_for(CATALOG, "products", "update").key,
        )

    def test_cost_view_and_update_are_independent(self):
        self.assertNotEqual(
            action_for(CATALOG, "products", "view_cost").key,
            action_for(CATALOG, "products", "update_cost").key,
        )

    def test_import_and_export_are_independent(self):
        self.assertNotEqual(
            action_for(CATALOG, "products", "import").key,
            action_for(CATALOG, "products", "export").key,
        )

    def test_cleanup_preview_and_execution_are_independent(self):
        self.assertNotEqual(
            action_for(CATALOG, "cleanup", "view").key,
            action_for(CATALOG, "cleanup", "execute").key,
        )

    def test_bulk_actions_are_independent(self):
        self.assertNotEqual(
            action_for(CATALOG, "products", "activate").key,
            action_for(CATALOG, "products", "bulk_activate").key,
        )

    def test_unknown_catalog_action_is_not_registered(self):
        self.assertIsNone(
            action_for(CATALOG, "products", "manage")
        )

    def test_product_delete_requires_cleanup_contract(self):
        self.assertIsNone(
            action_for(CATALOG, "products", "delete")
        )
        self.assertIsNotNone(
            action_for(CATALOG, "cleanup", "execute")
        )

    def test_business_configuration_contracts(self):
        for resource in ("categories", "subcategories", "brands", "units", "conversions"):
            for action in ("view", "create", "update", "delete"):
                self.assertIsNotNone(action_for(CATALOG, resource, action))
            self.assertEqual(action_for(CATALOG, resource, "status") is not None, resource != "conversions")

    def test_inventory_contracts_are_preserved(self):
        self.assertEqual(len(INVENTORY_ACTIONS), 22)
        for contract in INVENTORY_ACTIONS:
            self.assertEqual(BY_KEY[contract.key], contract)
