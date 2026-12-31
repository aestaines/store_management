from unittest.mock import patch

from django.test import SimpleTestCase

from apps.core.action_registry import (
    BY_KEY,
    INVENTORY,
    CATALOG,
)

from apps.core.action_security_policy import (
    ActionSecurity,
    DELEGABLE_ACTIONS,
    _OPERATIONAL,
    _SENSITIVE,
    _OWNER_CONTROLLED,
    security_classification,
    is_delegable_action,
)


class ActionSecurityPolicyTests(SimpleTestCase):

    def test_all_current_actions_are_classified(self):
        classified = (
            _OPERATIONAL
            | _SENSITIVE
            | _OWNER_CONTROLLED
        )

        self.assertEqual(classified, set(BY_KEY))

    def test_classifications_do_not_overlap(self):
        self.assertFalse(_OPERATIONAL & _SENSITIVE)
        self.assertFalse(_OPERATIONAL & _OWNER_CONTROLLED)
        self.assertFalse(_SENSITIVE & _OWNER_CONTROLLED)

    def test_inventory_view_is_operational(self):
        self.assertEqual(
            security_classification(
                f"{INVENTORY}.stock.view"
            ),
            ActionSecurity.OPERATIONAL,
        )

    def test_inventory_adjustment_is_sensitive(self):
        self.assertEqual(
            security_classification(
                f"{INVENTORY}.stock.adjust"
            ),
            ActionSecurity.SENSITIVE,
        )

    def test_stock_count_apply_is_sensitive(self):
        self.assertEqual(
            security_classification(
                f"{INVENTORY}.counts.apply"
            ),
            ActionSecurity.SENSITIVE,
        )

    def test_catalog_cost_is_sensitive(self):
        self.assertEqual(
            security_classification(
                f"{CATALOG}.products.view_cost"
            ),
            ActionSecurity.SENSITIVE,
        )

    def test_catalog_cleanup_is_owner_controlled(self):
        for action in ("view", "execute"):
            with self.subTest(action=action):
                self.assertEqual(
                    security_classification(
                        f"{CATALOG}.cleanup.{action}"
                    ),
                    ActionSecurity.OWNER_CONTROLLED,
                )

    def test_unknown_action_requires_review(self):
        self.assertEqual(
            security_classification("unknown.action"),
            ActionSecurity.REVIEW_REQUIRED,
        )

    def test_invalid_identifiers_fail_closed(self):
        for value in (None, 1, [], {}, True, ""):
            with self.subTest(value=value):
                self.assertEqual(
                    security_classification(value),
                    ActionSecurity.REVIEW_REQUIRED,
                )
                self.assertFalse(
                    is_delegable_action(value)
                )

    def test_action_identifiers_are_exact(self):
        key = f"{INVENTORY}.stock.view"

        for invalid in (
            key.upper(),
            key + " ",
            " " + key,
        ):
            with self.subTest(key=invalid):
                self.assertFalse(
                    is_delegable_action(invalid)
                )

    def test_no_actions_are_initially_delegable(self):
        self.assertEqual(
            DELEGABLE_ACTIONS,
            frozenset(),
        )

        for key in BY_KEY:
            with self.subTest(key=key):
                self.assertFalse(
                    is_delegable_action(key)
                )

    def test_explicitly_reviewed_operational_action(self):
        key = f"{INVENTORY}.stock.view"

        with patch(
            "apps.core.action_security_policy.DELEGABLE_ACTIONS",
            frozenset({key}),
        ):
            self.assertTrue(is_delegable_action(key))

    def test_explicitly_reviewed_sensitive_action(self):
        key = f"{INVENTORY}.stock.adjust"

        with patch(
            "apps.core.action_security_policy.DELEGABLE_ACTIONS",
            frozenset({key}),
        ):
            self.assertTrue(is_delegable_action(key))

    def test_owner_controlled_action_cannot_be_delegated(self):
        key = f"{CATALOG}.cleanup.execute"

        with patch(
            "apps.core.action_security_policy.DELEGABLE_ACTIONS",
            frozenset({key}),
        ):
            self.assertFalse(is_delegable_action(key))

    def test_unknown_action_cannot_be_delegated(self):
        key = "unknown.action"

        with patch(
            "apps.core.action_security_policy.DELEGABLE_ACTIONS",
            frozenset({key}),
        ):
            self.assertFalse(is_delegable_action(key))

    def test_review_required_registered_action_is_denied(self):
        key = f"{INVENTORY}.stock.view"

        with patch(
            "apps.core.action_security_policy._OPERATIONAL",
            frozenset(),
        ), patch(
            "apps.core.action_security_policy.DELEGABLE_ACTIONS",
            frozenset({key}),
        ):
            self.assertEqual(
                security_classification(key),
                ActionSecurity.REVIEW_REQUIRED,
            )
            self.assertFalse(is_delegable_action(key))

    def test_classification_counts(self):
        self.assertEqual(len(_OPERATIONAL), 21)
        self.assertIn("aes.retail.sales.kitchen.claim", _SENSITIVE)
        self.assertTrue({f"aes.retail.sales.payment_proofs.{code}" for code in (
            "view", "view_branch", "view_image", "approve", "reject")} <= _SENSITIVE)
        self.assertEqual(len(_SENSITIVE), len(BY_KEY) - len(_OPERATIONAL) - len(_OWNER_CONTROLLED))
        self.assertEqual(len(_OWNER_CONTROLLED), 3)
