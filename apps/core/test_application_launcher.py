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

    def test_two_authorized_destinations_share_one_workspace_card(self):
        from django.template import Context, Engine
        from django.template.loader_tags import BlockNode

        routes = {"personnel": "accounts:business_user_list", "settings": "stores:settings"}
        cards = launcher_cards(
            applications=APPLICATIONS, visible={reverse(route) for route in routes.values()},
            reviewed={f"aes.platform.{key}": {"route": route, "label": key, "status": "released"}
                      for key, route in routes.items()},
            browse=True, status_for=lambda key: SimpleNamespace(ready=True, reason="ready"),
        )
        template = Engine.get_default().get_template("stores/business_workspace_home.html")
        content = next(block for block in template.nodelist.get_nodes_by_type(BlockNode)
                       if block.name == "content")
        html = content.nodelist.render(Context({"launcher": cards}))
        self.assertEqual(html.count('data-workspace="business_admin"'), 1)
        for route in routes.values():
            self.assertIn(f'href="{reverse(route)}"', html)
