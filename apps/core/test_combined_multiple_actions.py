from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from apps.core.action_registry import (
    INVENTORY,
    CATALOG,
    action_for,
)
from apps.core.combined_authorization import (
    resolve_combined_actions,
)
from apps.core.dynamic_action_registry import (
    resolve_stock_count_actions,
)
from apps.core.effective_permissions import GrantDecision


class CombinedMultipleActionsTests(SimpleTestCase):

    def setUp(self):
        self.actor = SimpleNamespace(
            pk=1,
            is_authenticated=True,
        )

        self.update = action_for(
            INVENTORY, "counts", "update",
        )

        self.apply = action_for(
            INVENTORY, "counts", "apply",
        )

        self.cancel = action_for(
            INVENTORY, "counts", "cancel",
        )

        self.page = self.enterContext(
            patch(
                "apps.core.combined_authorization.resolve_page_access",
                return_value=GrantDecision(
                    True, "position_grant",
                ),
            )
        )

        self.action = self.enterContext(
            patch(
                "apps.core.combined_authorization.resolve_action_access",
                return_value=GrantDecision(
                    True, "position_action_grant",
                ),
            )
        )

    def resolve(self, **kwargs):
        arguments = {
            "actor": self.actor,
            "business_id": 1,
            "branch_id": 10,
            "page_key": "inventory.counts",
            "contracts": (self.update, self.apply),
        }

        arguments.update(kwargs)

        return resolve_combined_actions(**arguments)

    def test_all_actions_granted(self):
        decision = self.resolve()

        self.assertTrue(decision.granted)
        self.assertEqual(
            decision.reason,
            "page_and_actions_authorized",
        )

        self.assertEqual(self.action.call_count, 2)

    def test_first_action_denied(self):
        self.action.return_value = GrantDecision(
            False, "no_action_grant",
        )

        self.assertFalse(self.resolve().granted)
        self.assertEqual(self.action.call_count, 1)

    def test_second_action_denied(self):
        self.action.side_effect = [
            GrantDecision(True, "position_action_grant"),
            GrantDecision(False, "no_action_grant"),
        ]

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "no_action_grant",
        )

    def test_page_denied(self):
        self.page.return_value = GrantDecision(
            False, "no_page_grant",
        )

        self.assertFalse(self.resolve().granted)
        self.action.assert_not_called()

    def test_page_checked_only_once(self):
        self.resolve()
        self.page.assert_called_once()

    def test_empty_contracts_denied(self):
        decision = self.resolve(contracts=())

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "missing_required_actions",
        )

        self.page.assert_not_called()
        self.action.assert_not_called()

    def test_invalid_contract_collection_denied(self):
        for value in (None, {}, "apply", 123, True):
            with self.subTest(value=value):
                self.assertFalse(
                    self.resolve(contracts=value).granted
                )

    def test_invalid_contract_member_denied(self):
        for value in (None, {}, "apply", 123):
            with self.subTest(value=value):
                self.assertFalse(
                    self.resolve(
                        contracts=(self.update, value),
                    ).granted
                )

        self.page.assert_not_called()
        self.action.assert_not_called()

    def test_duplicate_actions_denied(self):
        decision = self.resolve(
            contracts=(self.update, self.update),
        )

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "duplicate_required_action",
        )

    def test_unknown_action_contract_denied(self):
        unknown = replace(
            self.apply,
            action="unknown",
        )

        self.assertFalse(
            self.resolve(
                contracts=(self.update, unknown),
            ).granted
        )

    def test_modified_contract_denied(self):
        modified = replace(
            self.apply,
            label="Modified action",
        )

        self.assertFalse(
            self.resolve(
                contracts=(modified,),
            ).granted
        )

    def test_unrelated_inventory_action_denied(self):
        transfer = action_for(
            INVENTORY, "transfers", "create",
        )

        decision = self.resolve(
            contracts=(self.update, transfer),
        )

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "page_action_mismatch",
        )

        self.page.assert_not_called()
        self.action.assert_not_called()

    def test_cross_module_action_denied(self):
        product = action_for(
            CATALOG, "products", "update",
        )

        self.assertFalse(
            self.resolve(
                contracts=(self.update, product),
            ).granted
        )

    def test_missing_business_denied(self):
        self.assertFalse(
            self.resolve(business_id=None).granted
        )

    def test_missing_branch_denied(self):
        self.assertFalse(
            self.resolve(branch_id=None).granted
        )

    def test_anonymous_actor_denied(self):
        actor = SimpleNamespace(
            is_authenticated=False,
        )

        self.assertFalse(
            self.resolve(actor=actor).granted
        )

    def test_scope_forwarded_to_all_actions(self):
        self.resolve()

        for call in self.action.call_args_list:
            self.assertEqual(
                call.kwargs["business_id"], 1,
            )

            self.assertEqual(
                call.kwargs["branch_id"], 10,
            )

            self.assertEqual(
                call.kwargs["actor"], self.actor,
            )

    def test_subscription_denial_preserved(self):
        self.action.side_effect = [
            GrantDecision(True, "position_action_grant"),
            GrantDecision(False, "outside_plan"),
        ]

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "outside_plan")

    def test_individual_denial_preserved(self):
        self.action.side_effect = [
            GrantDecision(True, "position_action_grant"),
            GrantDecision(False, "individual_action_deny"),
        ]

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "individual_action_deny",
        )

    def test_stock_count_apply_requires_both_actions(self):
        contracts = resolve_stock_count_actions(
            "apply",
            is_open=True,
        )

        self.assertEqual(
            contracts,
            (self.update, self.apply),
        )

        self.assertTrue(
            self.resolve(contracts=contracts).granted
        )

        self.assertEqual(self.action.call_count, 2)

    def test_stock_count_save_requires_update(self):
        contracts = resolve_stock_count_actions(
            "save",
            is_open=True,
        )

        self.assertEqual(contracts, (self.update,))

        self.assertTrue(
            self.resolve(contracts=contracts).granted
        )

        self.action.assert_called_once()

    def test_stock_count_cancel_requires_cancel(self):
        contracts = resolve_stock_count_actions(
            "cancel",
            is_open=True,
        )

        self.assertEqual(contracts, (self.cancel,))

        self.assertTrue(
            self.resolve(contracts=contracts).granted
        )

    def test_closed_stock_count_denied(self):
        contracts = resolve_stock_count_actions(
            "apply",
            is_open=False,
        )

        self.assertFalse(
            self.resolve(contracts=contracts).granted
        )

        self.page.assert_not_called()
        self.action.assert_not_called()

    def test_unknown_stock_count_operation_denied(self):
        contracts = resolve_stock_count_actions(
            "unknown",
            is_open=True,
        )

        self.assertFalse(
            self.resolve(contracts=contracts).granted
        )

        self.action.assert_not_called()
