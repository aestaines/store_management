from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from apps.core.action_registry import INVENTORY, CATALOG
from apps.core.combined_authorization import (
    resolve_combined_access,
)
from apps.core.effective_permissions import GrantDecision


class CombinedAuthorizationTests(SimpleTestCase):

    def setUp(self):
        self.actor = SimpleNamespace(
            pk=1,
            is_authenticated=True,
        )

        self.page = self.enterContext(
            patch(
                "apps.core.combined_authorization.resolve_page_access",
                return_value=GrantDecision(
                    True,
                    "position_grant",
                ),
            )
        )

        self.action = self.enterContext(
            patch(
                "apps.core.combined_authorization.resolve_action_access",
                return_value=GrantDecision(
                    True,
                    "position_action_grant",
                ),
            )
        )

    def resolve(self, **kwargs):
        arguments = {
            "actor": self.actor,
            "business_id": 1,
            "branch_id": 10,
            "page_key": "inventory.overview",
            "module_key": INVENTORY,
            "resource_code": "stock",
            "action_code": "view",
        }

        arguments.update(kwargs)

        return resolve_combined_access(**arguments)

    def test_both_permissions_granted(self):
        decision = self.resolve()

        self.assertTrue(decision.granted)
        self.assertEqual(
            decision.reason,
            "page_and_action_authorized",
        )

    def test_page_granted_action_denied(self):
        self.action.return_value = GrantDecision(
            False,
            "no_action_grant",
        )

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "no_action_grant",
        )

    def test_page_denied_action_granted(self):
        self.page.return_value = GrantDecision(
            False,
            "no_page_grant",
        )

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "no_page_grant",
        )

        self.action.assert_not_called()

    def test_both_permissions_denied(self):
        self.page.return_value = GrantDecision(
            False,
            "no_page_grant",
        )

        self.action.return_value = GrantDecision(
            False,
            "no_action_grant",
        )

        self.assertFalse(self.resolve().granted)
        self.action.assert_not_called()

    def test_missing_business_denied(self):
        decision = self.resolve(business_id=None)

        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "missing_scope")

        self.page.assert_not_called()
        self.action.assert_not_called()

    def test_missing_branch_denied(self):
        decision = self.resolve(branch_id=None)

        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "missing_scope")

        self.page.assert_not_called()
        self.action.assert_not_called()

    def test_anonymous_actor_denied(self):
        actor = SimpleNamespace(
            is_authenticated=False,
        )

        decision = self.resolve(actor=actor)

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "unauthenticated",
        )

        self.page.assert_not_called()
        self.action.assert_not_called()

    def test_unknown_action_denied(self):
        decision = self.resolve(
            action_code="unknown",
        )

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "unknown_action",
        )

        self.page.assert_not_called()
        self.action.assert_not_called()

    def test_unknown_page_denied(self):
        decision = self.resolve(
            page_key="unknown.page",
        )

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "page_action_mismatch",
        )

    def test_unrelated_page_same_module_denied(self):
        decision = self.resolve(
            page_key="inventory.transfers",
        )

        self.assertFalse(decision.granted)

        self.page.assert_not_called()
        self.action.assert_not_called()

    def test_cross_module_page_denied(self):
        decision = self.resolve(
            page_key="catalog.products",
        )

        self.assertFalse(decision.granted)

    def test_stock_overview_cannot_authorize_adjustment(self):
        decision = self.resolve(
            action_code="adjust",
        )

        self.assertFalse(decision.granted)

    def test_adjustment_uses_registered_page(self):
        decision = self.resolve(
            page_key="inventory.adjustments",
            action_code="adjust",
        )

        self.assertTrue(decision.granted)

    def test_products_page_cannot_authorize_cleanup(self):
        decision = self.resolve(
            page_key="catalog.products",
            module_key=CATALOG,
            resource_code="cleanup",
            action_code="execute",
        )

        self.assertFalse(decision.granted)

    def test_page_scope_forwarded_exactly(self):
        self.resolve()

        self.page.assert_called_once_with(
            actor=self.actor,
            business_id=1,
            branch_id=10,
            page_key="inventory.overview",
        )

    def test_action_scope_forwarded_exactly(self):
        self.resolve()

        self.action.assert_called_once_with(
            actor=self.actor,
            business_id=1,
            branch_id=10,
            module_key=INVENTORY,
            resource_code="stock",
            action_code="view",
        )

    def test_subscription_denial_preserved(self):
        self.page.return_value = GrantDecision(
            False,
            "outside_plan",
        )

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "outside_plan")

    def test_branch_denial_preserved(self):
        self.action.return_value = GrantDecision(
            False,
            "branch_not_assigned",
        )

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "branch_not_assigned",
        )

    def test_individual_action_deny_preserved(self):
        self.action.return_value = GrantDecision(
            False,
            "individual_action_deny",
        )

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "individual_action_deny",
        )

    def test_platform_account_denial_preserved(self):
        self.action.return_value = GrantDecision(
            False,
            "inactive_or_platform",
        )

        self.assertFalse(self.resolve().granted)

    def test_invalid_page_input_denied(self):
        for value in (None, [], {}, True, 123):
            with self.subTest(value=value):
                self.assertFalse(
                    self.resolve(page_key=value).granted
                )
