from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, RequestFactory

from apps.core.action_registry import INVENTORY, CATALOG
from apps.core.combined_request_access import (
    resolve_static_request_access,
)
from apps.core.effective_permissions import GrantDecision


class CombinedRequestAccessTests(SimpleTestCase):

    def setUp(self):
        self.factory = RequestFactory()

        self.actor = SimpleNamespace(
            pk=1,
            is_authenticated=True,
            is_active=True,
            is_superuser=False,
            is_staff=False,
        )

        self.branch = SimpleNamespace(
            pk=10,
            business_entity_id=20,
        )

        self.workspace = self.enterContext(
            patch(
                "apps.core.combined_request_access.current",
                return_value=self.branch,
            )
        )

        self.routes = self.enterContext(
            patch(
                "apps.core.combined_request_access.PageRoute.objects.filter"
            )
        )

        self.routes.return_value.exists.return_value = True

        self.combined = self.enterContext(
            patch(
                "apps.core.combined_request_access.resolve_combined_access",
                return_value=GrantDecision(
                    True,
                    "page_and_action_authorized",
                ),
            )
        )

    def request(
        self,
        route="inventory:overview",
        method="GET",
        data=None,
        kwargs=None,
    ):
        request = self.factory.generic(
            method,
            "/test/",
        )

        if method == "GET":
            request = self.factory.get(
                "/test/",
                data or {},
            )

        elif method == "POST":
            request = self.factory.post(
                "/test/",
                data or {},
            )

        request.user = self.actor

        request.resolver_match = SimpleNamespace(
            view_name=route,
            kwargs=kwargs or {},
        )

        return request

    def resolve(self, **kwargs):
        return resolve_static_request_access(
            self.request(**kwargs)
        )

    def test_inventory_overview_authorized(self):
        self.assertTrue(self.resolve().granted)

        self.combined.assert_called_once_with(
            actor=self.actor,
            business_id=20,
            branch_id=10,
            page_key="inventory.overview",
            module_key=INVENTORY,
            resource_code="stock",
            action_code="view",
        )

    def test_head_request_authorized(self):
        self.assertTrue(
            self.resolve(method="HEAD").granted
        )

    def test_inventory_adjustment_post(self):
        self.assertTrue(
            self.resolve(
                route="inventory:adjust",
                method="POST",
            ).granted
        )

        self.assertEqual(
            self.combined.call_args.kwargs["action_code"],
            "adjust",
        )

    def test_catalog_product_list(self):
        self.assertTrue(
            self.resolve(
                route="catalog:product_list",
            ).granted
        )

        arguments = self.combined.call_args.kwargs

        self.assertEqual(
            arguments["module_key"],
            CATALOG,
        )

        self.assertEqual(
            arguments["page_key"],
            "catalog.products",
        )

        self.assertEqual(
            arguments["action_code"],
            "view",
        )

    def test_catalog_product_edit(self):
        self.assertTrue(
            self.resolve(
                route="catalog:product_edit",
                method="POST",
                kwargs={"pk": 100},
            ).granted
        )

        self.assertEqual(
            self.combined.call_args.kwargs["action_code"],
            "update",
        )

    def test_anonymous_actor_denied(self):
        self.actor.is_authenticated = False

        self.assertFalse(self.resolve().granted)
        self.workspace.assert_not_called()
        self.combined.assert_not_called()

    def test_inactive_actor_denied(self):
        self.actor.is_active = False

        self.assertFalse(self.resolve().granted)
        self.combined.assert_not_called()

    def test_platform_actor_denied(self):
        self.actor.is_superuser = True

        self.assertFalse(self.resolve().granted)
        self.combined.assert_not_called()

    def test_django_staff_actor_denied(self):
        self.actor.is_staff = True

        self.assertFalse(self.resolve().granted)
        self.combined.assert_not_called()

    def test_missing_resolver_match_denied(self):
        request = self.request()
        request.resolver_match = None

        self.assertFalse(
            resolve_static_request_access(request).granted
        )

        self.combined.assert_not_called()

    def test_unknown_route_denied(self):
        self.assertFalse(
            self.resolve(
                route="unknown:route",
            ).granted
        )

        self.combined.assert_not_called()

    def test_unregistered_method_denied(self):
        self.assertFalse(
            self.resolve(method="POST").granted
        )

        self.combined.assert_not_called()

    def test_unsupported_methods_denied(self):
        for method in ("PUT", "PATCH", "DELETE", "OPTIONS"):
            with self.subTest(method=method):
                self.assertFalse(
                    self.resolve(method=method).granted
                )

        self.combined.assert_not_called()

    def test_unsynchronized_route_denied(self):
        self.routes.return_value.exists.return_value = False

        decision = self.resolve()

        self.assertFalse(decision.granted)

        self.assertEqual(
            decision.reason,
            "unsynchronized_route",
        )

        self.combined.assert_not_called()

    def test_exact_route_registry_lookup(self):
        self.resolve()

        self.routes.assert_called_once_with(
            route_name="inventory:overview",
            slug="",
            page_id="inventory.overview",
            page__is_active=True,
            page__module_id=INVENTORY,
        )

    def test_missing_workspace_denied(self):
        self.workspace.return_value = None

        self.assertFalse(self.resolve().granted)
        self.combined.assert_not_called()

    def test_workspace_without_business_denied(self):
        self.branch.business_entity_id = None

        self.assertFalse(self.resolve().granted)
        self.combined.assert_not_called()

    def test_submitted_scope_cannot_replace_workspace(self):
        self.resolve(
            data={
                "business_id": 999,
                "branch_id": 888,
                "store_id": 777,
            },
        )

        arguments = self.combined.call_args.kwargs

        self.assertEqual(arguments["business_id"], 20)
        self.assertEqual(arguments["branch_id"], 10)

    def test_submitted_action_cannot_replace_route_action(self):
        self.resolve(
            route="inventory:adjust",
            method="POST",
            data={
                "action": "view",
                "action_code": "view",
                "page_key": "inventory.overview",
            },
        )

        arguments = self.combined.call_args.kwargs

        self.assertEqual(arguments["action_code"], "adjust")

        self.assertEqual(
            arguments["page_key"],
            "inventory.adjustments",
        )

    def test_dynamic_toggle_routes_denied(self):
        for route in (
            "catalog:product_toggle",
            "catalog:variant_toggle",
            "catalog:product_bulk_status",
        ):
            with self.subTest(route=route):
                self.assertFalse(
                    self.resolve(
                        route=route,
                        method="POST",
                    ).granted
                )

        self.combined.assert_not_called()

    def test_stock_count_post_requires_dynamic_adapter(self):
        self.assertFalse(
            self.resolve(
                route="inventory:count_detail",
                method="POST",
                kwargs={"pk": 100},
            ).granted
        )

        self.combined.assert_not_called()

    def test_stock_count_get_uses_view_capability(self):
        self.assertTrue(
            self.resolve(
                route="inventory:count_detail",
                kwargs={"pk": 100},
            ).granted
        )

        arguments = self.combined.call_args.kwargs

        self.assertEqual(arguments["resource_code"], "counts")
        self.assertEqual(arguments["action_code"], "view")

    def test_combined_denial_preserved(self):
        self.combined.return_value = GrantDecision(
            False,
            "individual_action_deny",
        )

        decision = self.resolve()

        self.assertFalse(decision.granted)

        self.assertEqual(
            decision.reason,
            "individual_action_deny",
        )

    def test_barcode_delete_get_denied(self):
        self.assertFalse(
            self.resolve(
                route="catalog:barcode_delete",
                kwargs={"pk": 100},
            ).granted
        )

        self.combined.assert_not_called()

    def test_barcode_delete_post_resolves_delete(self):
        self.assertTrue(
            self.resolve(
                route="catalog:barcode_delete",
                method="POST",
                kwargs={"pk": 100},
            ).granted
        )

        arguments = self.combined.call_args.kwargs

        self.assertEqual(arguments["resource_code"], "barcodes")
        self.assertEqual(arguments["action_code"], "delete")
