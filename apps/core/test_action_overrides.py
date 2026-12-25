from django.test import SimpleTestCase

from .action_overrides import resolve_action_override


class ActionOverrideTests(SimpleTestCase):

    VIEW = "aes.retail.inventory.stock.view"
    ADJUST = "aes.retail.inventory.stock.adjust"
    EXPORT = "aes.retail.inventory.expiry.export"

    def resolve(self, **kwargs):
        params = {
            "capability_key": self.VIEW,
            "eligible": True,
            "inherited": True,
            "overrides": (),
        }
        params.update(kwargs)
        return resolve_action_override(**params)

    def test_inherit_allowed_position(self):
        decision = self.resolve()
        self.assertTrue(decision.granted)
        self.assertEqual(
            decision.reason, "position_action_grant"
        )

    def test_inherit_denied_position(self):
        self.assertFalse(
            self.resolve(inherited=False).granted
        )

    def test_individual_allow(self):
        decision = self.resolve(
            inherited=False,
            overrides=[(self.VIEW, "allow")],
        )
        self.assertTrue(decision.granted)
        self.assertEqual(
            decision.reason, "individual_action_allow"
        )

    def test_individual_deny(self):
        decision = self.resolve(
            overrides=[(self.VIEW, "deny")],
        )
        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason, "individual_action_deny"
        )

    def test_deny_wins_over_allow(self):
        self.assertFalse(
            self.resolve(
                overrides=[
                    (self.VIEW, "allow"),
                    (self.VIEW, "deny"),
                ],
            ).granted
        )

    def test_deny_wins_regardless_of_order(self):
        self.assertFalse(
            self.resolve(
                overrides=[
                    (self.VIEW, "deny"),
                    (self.VIEW, "allow"),
                ],
            ).granted
        )

    def test_ineligible_action_cannot_be_allowed(self):
        self.assertFalse(
            self.resolve(
                eligible=False,
                overrides=[(self.VIEW, "allow")],
            ).granted
        )

    def test_unknown_action_denied(self):
        self.assertFalse(
            self.resolve(
                capability_key="unknown.action",
            ).granted
        )

    def test_unrelated_allow_does_not_grant(self):
        self.assertFalse(
            self.resolve(
                inherited=False,
                overrides=[(self.ADJUST, "allow")],
            ).granted
        )

    def test_unrelated_deny_preserves_inheritance(self):
        self.assertTrue(
            self.resolve(
                overrides=[(self.ADJUST, "deny")],
            ).granted
        )

    def test_view_allow_does_not_grant_adjust(self):
        self.assertFalse(
            self.resolve(
                capability_key=self.ADJUST,
                inherited=False,
                overrides=[(self.VIEW, "allow")],
            ).granted
        )

    def test_export_allow_does_not_grant_stock_view(self):
        self.assertFalse(
            self.resolve(
                inherited=False,
                overrides=[(self.EXPORT, "allow")],
            ).granted
        )

    def test_legacy_allow_requires_review(self):
        decision = self.resolve(
            overrides=[("manage_inventory", "allow")],
        )
        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "legacy_override_requires_review",
        )

    def test_legacy_deny_requires_review(self):
        self.assertFalse(
            self.resolve(
                overrides=[
                    ("accounts.manage_inventory", "deny"),
                ],
            ).granted
        )

    def test_unknown_override_requires_review(self):
        self.assertFalse(
            self.resolve(
                overrides=[("unknown.action", "allow")],
            ).granted
        )

    def test_invalid_override_decision(self):
        self.assertFalse(
            self.resolve(
                overrides=[(self.VIEW, "manage")],
            ).granted
        )

    def test_malformed_override(self):
        self.assertFalse(
            self.resolve(
                overrides=[(self.VIEW,)],
            ).granted
        )

    def test_invalid_inherited_grant(self):
        self.assertFalse(
            self.resolve(inherited="yes").granted
        )

    def test_invalid_eligibility(self):
        self.assertFalse(
            self.resolve(eligible="yes").granted
        )

    def test_case_sensitive_capability(self):
        self.assertFalse(
            self.resolve(
                capability_key=self.VIEW.upper(),
            ).granted
        )

    def test_duplicate_allow_is_idempotent(self):
        self.assertTrue(
            self.resolve(
                inherited=False,
                overrides=[
                    (self.VIEW, "allow"),
                    (self.VIEW, "allow"),
                ],
            ).granted
        )
