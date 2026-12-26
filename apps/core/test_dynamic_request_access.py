from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, RequestFactory

from apps.core.dynamic_request_access import (
    resolve_dynamic_request_access,
    _bulk_ids,
)
from apps.core.effective_permissions import GrantDecision


class DynamicRequestAccessTests(SimpleTestCase):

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

        prefix = "apps.core.dynamic_request_access."

        self.workspace = self.enterContext(
            patch(prefix + "current", return_value=self.branch)
        )

        self.routes = self.enterContext(
            patch(prefix + "PageRoute.objects.filter")
        )
        self.routes.return_value.exists.return_value = True

        self.products = self.enterContext(
            patch(prefix + "Product.objects.filter")
        )

        self.variants = self.enterContext(
            patch(prefix + "ProductVariant.objects.filter")
        )

        self.combined = self.enterContext(
            patch(
                prefix + "resolve_combined_access",
                return_value=GrantDecision(True, "authorized"),
            )
        )

        self.products.return_value.first.return_value = (
            SimpleNamespace(is_active=True)
        )

        self.variants.return_value.first.return_value = (
            SimpleNamespace(
                is_active=True,
                is_default=False,
            )
        )

    def request(
        self,
        route="catalog:product_toggle",
        method="POST",
        data=None,
        pk=100,
    ):
        if method == "POST":
            request = self.factory.post("/test/", data or {})
        else:
            request = self.factory.generic(method, "/test/")

        request.user = self.actor

        request.resolver_match = SimpleNamespace(
            view_name=route,
            kwargs={"pk": pk},
        )

        return request

    def resolve(self, **kwargs):
        return resolve_dynamic_request_access(
            self.request(**kwargs)
        )

    def assert_action(self, resource, action):
        arguments = self.combined.call_args.kwargs

        self.assertEqual(arguments["resource_code"], resource)
        self.assertEqual(arguments["action_code"], action)
        self.assertEqual(arguments["business_id"], 20)
        self.assertEqual(arguments["branch_id"], 10)
        self.assertEqual(arguments["page_key"], "catalog.products")

    def test_active_product_requires_deactivate(self):
        self.assertTrue(self.resolve().granted)
        self.assert_action("products", "deactivate")

    def test_inactive_product_requires_activate(self):
        self.products.return_value.first.return_value.is_active = False

        self.assertTrue(self.resolve().granted)
        self.assert_action("products", "activate")

    def test_product_query_is_tenant_scoped(self):
        self.resolve()

        self.products.assert_called_once_with(
            pk=100,
            business_entity_id=20,
        )

    def test_missing_or_foreign_product_denied(self):
        self.products.return_value.first.return_value = None

        self.assertFalse(self.resolve().granted)
        self.combined.assert_not_called()

    def test_active_variant_requires_deactivate(self):
        self.assertTrue(
            self.resolve(route="catalog:variant_toggle").granted
        )
        self.assert_action("variants", "deactivate")

    def test_inactive_variant_requires_activate(self):
        self.variants.return_value.first.return_value.is_active = False

        self.assertTrue(
            self.resolve(route="catalog:variant_toggle").granted
        )
        self.assert_action("variants", "activate")

    def test_variant_query_is_tenant_scoped(self):
        self.resolve(route="catalog:variant_toggle")

        self.variants.assert_called_once_with(
            pk=100,
            product__business_entity_id=20,
        )

    def test_default_variant_denied(self):
        self.variants.return_value.first.return_value.is_default = True

        self.assertFalse(
            self.resolve(route="catalog:variant_toggle").granted
        )
        self.combined.assert_not_called()

    def test_missing_or_foreign_variant_denied(self):
        self.variants.return_value.first.return_value = None

        self.assertFalse(
            self.resolve(route="catalog:variant_toggle").granted
        )
        self.combined.assert_not_called()

    def test_bulk_archive(self):
        self.products.return_value.values_list.return_value = [1, 2]

        self.assertTrue(
            self.resolve(
                route="catalog:product_bulk_status",
                data={
                    "action": "archive",
                    "product_ids": ["1", "2"],
                },
            ).granted
        )

        self.assert_action("products", "bulk_deactivate")

    def test_bulk_restore(self):
        self.products.return_value.values_list.return_value = [1]

        self.assertTrue(
            self.resolve(
                route="catalog:product_bulk_status",
                data={
                    "action": "restore",
                    "product_ids": ["1"],
                },
            ).granted
        )

        self.assert_action("products", "bulk_activate")

    def test_bulk_partial_selection_denied(self):
        self.products.return_value.values_list.return_value = [1]

        self.assertFalse(
            self.resolve(
                route="catalog:product_bulk_status",
                data={
                    "action": "archive",
                    "product_ids": ["1", "2"],
                },
            ).granted
        )

        self.combined.assert_not_called()

    def test_bulk_unknown_operation_denied(self):
        self.assertFalse(
            self.resolve(
                route="catalog:product_bulk_status",
                data={
                    "action": "delete",
                    "product_ids": ["1"],
                },
            ).granted
        )

        self.products.assert_not_called()

    def test_bulk_ambiguous_operation_denied(self):
        self.assertFalse(
            self.resolve(
                route="catalog:product_bulk_status",
                data={
                    "action": ["archive", "restore"],
                    "product_ids": ["1"],
                },
            ).granted
        )

        self.products.assert_not_called()

    def test_invalid_bulk_ids(self):
        for values in (
            [],
            ["0"],
            ["-1"],
            ["abc"],
            ["1", "abc"],
            ["1.5"],
            ["12345678901234567890"],
            ["1"] * 501,
            [str(2**63)],
        ):
            with self.subTest(values=values[:3]):
                self.assertIsNone(_bulk_ids(values))

    def test_duplicate_bulk_ids_normalized(self):
        self.assertEqual(
            _bulk_ids(["1", "1", "2"]),
            {1, 2},
        )

    def test_invalid_record_ids_denied(self):
        for pk in (None, True, 0, -1, "100", 2**63):
            with self.subTest(pk=pk):
                self.assertFalse(self.resolve(pk=pk).granted)

        self.products.assert_not_called()

    def test_get_denied(self):
        self.assertFalse(self.resolve(method="GET").granted)
        self.products.assert_not_called()

    def test_anonymous_denied(self):
        self.actor.is_authenticated = False

        self.assertFalse(self.resolve().granted)
        self.workspace.assert_not_called()

    def test_inactive_actor_denied(self):
        self.actor.is_active = False

        self.assertFalse(self.resolve().granted)
        self.products.assert_not_called()

    def test_platform_administrator_denied(self):
        self.actor.is_superuser = True

        self.assertFalse(self.resolve().granted)
        self.products.assert_not_called()

    def test_django_staff_denied(self):
        self.actor.is_staff = True

        self.assertFalse(self.resolve().granted)
        self.products.assert_not_called()

    def test_missing_workspace_denied(self):
        self.workspace.return_value = None

        self.assertFalse(self.resolve().granted)
        self.products.assert_not_called()

    def test_unsynchronized_route_denied(self):
        self.routes.return_value.exists.return_value = False

        self.assertFalse(self.resolve().granted)
        self.products.assert_not_called()

    def test_submitted_state_and_scope_ignored(self):
        self.resolve(
            data={
                "is_active": "false",
                "action": "activate",
                "business_id": 999,
                "branch_id": 999,
            },
        )

        self.assert_action("products", "deactivate")

    def test_combined_denial_preserved(self):
        self.combined.return_value = GrantDecision(
            False,
            "individual_action_deny",
        )

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "individual_action_deny")

    def test_conversion_delete_requires_review(self):
        decision = self.resolve(
            route="catalog:conversion_delete",
        )

        self.assertFalse(decision.granted)

        self.assertEqual(
            decision.reason,
            "conversion_route_requires_review",
        )

        self.combined.assert_not_called()

    def test_unknown_route_denied(self):
        self.assertFalse(
            self.resolve(route="unknown:route").granted
        )

        self.combined.assert_not_called()
