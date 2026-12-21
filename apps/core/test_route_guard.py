from types import SimpleNamespace

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase

from apps.core.decorators import personnel_or_legacy


class PersonnelRouteGuardTests(SimpleTestCase):
    def setUp(self):
        self.handler = personnel_or_legacy(lambda view: lambda request: "legacy")(
            lambda request: "allowed"
        )

    def test_registered_route_with_permission(self):
        request = SimpleNamespace(
            resolver_match=SimpleNamespace(view_name="dashboard:index"),
            operational_access={"view_dashboard"},
        )
        self.assertEqual(self.handler(request), "allowed")

    def test_registered_route_without_permission(self):
        request = SimpleNamespace(
            resolver_match=SimpleNamespace(view_name="dashboard:index"),
            operational_access=set(),
        )
        with self.assertRaises(PermissionDenied):
            self.handler(request)

    def test_unregistered_route_denied_even_with_null_action(self):
        request = SimpleNamespace(
            resolver_match=SimpleNamespace(view_name="unknown:route"),
            operational_access={None},
        )
        with self.assertRaises(PermissionDenied):
            self.handler(request)

    def test_missing_resolver_denied(self):
        with self.assertRaises(PermissionDenied):
            self.handler(SimpleNamespace(operational_access=set()))

    def test_legacy_fallback_preserved(self):
        self.assertEqual(self.handler(SimpleNamespace()), "legacy")
