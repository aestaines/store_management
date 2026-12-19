"""Guard the mapping between deployed modules and existing navigation routes."""
from django.test import SimpleTestCase

from apps.core.module_manifests import PLUGINS
from apps.core.navigation import NAVIGATION
from apps.core.registry import validate


class NavigationRegistryContractTests(SimpleTestCase):
    def test_every_module_entry_route_has_existing_navigation(self):
        routes = {
            item["url"]
            for entry in NAVIGATION
            for item in entry.get("items", [entry])
        }
        definitions = validate(PLUGINS)
        self.assertFalse(
            {definition["route"] for definition in definitions.values()} - routes
        )

    def test_navigation_routes_are_unique(self):
        routes = [
            item["url"]
            for entry in NAVIGATION
            for item in entry.get("items", [entry])
        ]
        self.assertEqual(len(routes), len(set(routes)))
