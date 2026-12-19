from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.accounts.business_access import create_business_entity
from apps.core.navigation import build_navigation, sidebar_groups


class WorkspaceNavigationTests(TestCase):
    def test_owner_sees_organization_without_platform_tools(self):
        owner = get_user_model().objects.create_user(username="menuowner", email="menuowner@example.com")
        create_business_entity(owner=owner, code="MNU", registered_name="Menu Example")
        nav = build_navigation(owner, "organization:personnel")
        groups = sidebar_groups(nav)
        self.assertEqual([g["label"] for g in groups if g.get("expanded")], ["Administration"])
        self.assertEqual([link["label"] for link in nav if link.get("active")], ["Organization Management"])
        self.assertNotIn("Platform", [g["label"] for g in groups])
        self.assertFalse(any(link["label"].startswith("Platform ") for link in nav))

    def test_search_source_contains_only_visible_links_and_no_empty_groups(self):
        user = get_user_model().objects.create_user(username="menustaff", email="menustaff@example.com")
        nav = build_navigation(user, "organization:personnel")
        groups = sidebar_groups(nav)
        self.assertNotIn("Organization Management", [item["label"] for item in nav])
        self.assertFalse(any(link.get("active") for link in nav))
        self.assertTrue(all(group["links"] for group in groups if group["type"] == "section"))
        visible = [link for group in groups for link in group.get("links", [group])]
        self.assertEqual(visible, [item for item in nav if item["type"] == "link"])
