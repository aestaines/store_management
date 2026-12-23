from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .effective_permissions import GrantDecision
from .page_navigation import build_page_navigation


class PageNavigationTests(SimpleTestCase):
    def setUp(self):
        self.actor = SimpleNamespace(is_authenticated=True, is_active=True, is_superuser=False)
        self.branch = SimpleNamespace(pk=12, business_entity_id=34, is_active=True)

    def build(self, routes=(), current="dashboard:index"):
        return build_page_navigation(actor=self.actor, branch=self.branch,
                                     current=current, reviewed_routes=routes)

    @patch("apps.core.page_navigation.resolve_page_route_access")
    def test_default_and_unreviewed_routes_are_hidden(self, guard):
        self.assertEqual(self.build(), [])
        self.assertEqual(self.build(("accounts:user_list", "unknown:route")), [])
        guard.assert_not_called()

    @patch("apps.core.page_navigation.resolve_page_route_access")
    def test_only_granted_reviewed_routes_and_nonempty_groups(self, guard):
        allowed = {"dashboard:index", "sales:sale_list"}
        guard.side_effect = lambda **kwargs: GrantDecision(kwargs["route_name"] in allowed, "test")
        result = self.build(("dashboard:index", "sales:sale_list", "inventory:overview"))
        self.assertEqual([item["label"] for item in result], ["Dashboard", "Sales", "Transactions"])
        self.assertEqual(result[0]["href"], reverse("dashboard:index"))
        self.assertTrue(result[0]["active"])
        self.assertFalse(result[-1]["active"])
        for call in guard.call_args_list:
            self.assertIs(call.kwargs["actor"], self.actor)
            self.assertEqual(call.kwargs["business_id"], 34)
            self.assertEqual(call.kwargs["branch_id"], 12)

    @patch("apps.core.page_navigation.resolve_page_route_access", return_value=GrantDecision(False, "suspended"))
    def test_denied_pages_leave_no_empty_sections(self, guard):
        self.assertEqual(self.build(("dashboard:index", "sales:sale_list")), [])
        self.assertEqual(guard.call_count, 2)

    @patch("apps.core.page_navigation.resolve_page_route_access")
    def test_invalid_identity_or_workspace_never_calls_resolver(self, guard):
        for attr, value in (("is_authenticated", False), ("is_active", False), ("is_superuser", True)):
            original = getattr(self.actor, attr)
            setattr(self.actor, attr, value)
            self.assertEqual(self.build(("dashboard:index",)), [])
            setattr(self.actor, attr, original)
        self.branch.is_active = False
        self.assertEqual(self.build(("dashboard:index",)), [])
        self.branch.is_active = True
        self.branch.business_entity_id = None
        self.assertEqual(self.build(("dashboard:index",)), [])
        self.branch = None
        self.assertEqual(self.build(("dashboard:index",)), [])
        guard.assert_not_called()


class PageNavigationArrangementTests(TestCase):
    @patch("apps.core.page_navigation.resolve_page_route_access")
    def test_arrangement_preserves_authorized_subset(self, guard):
        from .models import RegisteredModule

        actor = SimpleNamespace(is_authenticated=True, is_active=True, is_superuser=False)
        branch = SimpleNamespace(pk=12, business_entity_id=34, is_active=True)
        for key, label, order in (
            ("aes.platform.dashboard", "Workspace", 20),
            ("aes.retail.sales", "Sales records", 10),
            ("aes.retail.inventory", "Private inventory", 1),
        ):
            RegisteredModule.objects.create(
                key=key, plugin=key.rsplit(".", 1)[0], definition={},
                available=True, enabled=True, sidebar_group="Operations",
                sort_order=order, label_override=label,
            )
        guard.side_effect = lambda **kwargs: GrantDecision(
            kwargs["route_name"] != "inventory:overview", "test")
        result = build_page_navigation(
            actor=actor, branch=branch, current="dashboard:index",
            reviewed_routes=("dashboard:index", "sales:sale_list", "inventory:overview"),
            apply_arrangement=True,
        )
        self.assertEqual([item["label"] for item in result],
                         ["Operations", "Sales records", "Workspace"])
        self.assertEqual([item["href"] for item in result if item["type"] == "link"],
                         [reverse("sales:sale_list"), reverse("dashboard:index")])
        self.assertTrue(result[-1]["active"])
