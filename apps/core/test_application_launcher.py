from types import SimpleNamespace
from unittest import TestCase

from django.urls import reverse

from .application_launcher import launcher_cards
from .application_registry import APPLICATIONS


class LauncherTests(TestCase):
    def cards(self, *, browse=False, visible=True, reason="ready", state="released"):
        route = "inventory:overview"
        return launcher_cards(
            applications=APPLICATIONS, visible={reverse(route)} if visible else set(),
            reviewed={"aes.retail.inventory": {"route": route, "label": "Inventory", "status": state}},
            browse=browse, status_for=lambda key: SimpleNamespace(ready=reason == "ready", reason=reason),
        )

    def test_employee_only_sees_authorized_shortcuts(self):
        cards = self.cards()
        self.assertEqual([card["href"] for card in cards["available"]], [reverse("inventory:overview")])
        self.assertFalse(cards["upcoming"])
        self.assertFalse(self.cards(visible=False)["available"])
        self.assertFalse(self.cards(reason="outside_plan")["locked"])

    def test_catalog_authority_never_grants_a_route(self):
        self.assertFalse(self.cards(browse=True, visible=False)["available"])
        cards = self.cards(browse=True, visible=False, reason="outside_plan")
        self.assertEqual(len(cards["locked"]), 1)
        self.assertNotIn("href", cards["locked"][0])
        self.assertTrue(cards["upcoming"])
        self.assertFalse(cards["available"])

    def test_setup_and_revocation_are_not_upgrade_prompts(self):
        for reason in ("setup", "suspended", "outside_term", "unavailable", "inactive", "no_subscription"):
            with self.subTest(reason=reason):
                cards = self.cards(browse=True, reason=reason)
                self.assertFalse(cards["available"] or cards["locked"])

    def test_unreleased_module_cannot_open_or_be_sold(self):
        for reason in ("ready", "outside_plan"):
            cards = self.cards(browse=True, reason=reason, state="maintenance")
            self.assertFalse(cards["available"] or cards["locked"])
