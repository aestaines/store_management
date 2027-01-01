from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, RequestFactory

from apps.core.effective_permissions import GrantDecision
from apps.core.stock_count_request_access import (
    resolve_stock_count_request_access,
)
from apps.inventory.models import StockCount


class StockCountRequestAccessTests(SimpleTestCase):

    def setUp(self):
        self.factory = RequestFactory()

        self.actor = SimpleNamespace(
            pk=1,
            is_authenticated=True,
            is_active=True,
            is_staff=False,
            is_superuser=False,
        )

        self.branch = SimpleNamespace(
            pk=10,
            business_entity_id=20,
        )

        self.count = SimpleNamespace(
            pk=100,
            status=StockCount.Status.OPEN,
        )

        prefix = "apps.core.stock_count_request_access."

        self.workspace = self.enterContext(
            patch(prefix + "current", return_value=self.branch)
        )

        self.routes = self.enterContext(
            patch(prefix + "PageRoute.objects.filter")
        )

        self.routes.return_value.exists.return_value = True

        self.counts = self.enterContext(
            patch(prefix + "StockCount.objects.filter")
        )

        self.counts.return_value.first.return_value = self.count

        self.items = self.enterContext(
            patch(prefix + "StockCountItem.objects.filter")
        )

        self.items.return_value.filter.return_value.exists.return_value = False

        self.combined = self.enterContext(
            patch(
                prefix + "resolve_combined_actions",
                return_value=GrantDecision(True, "authorized"),
            )
        )

    def request(
        self,
        action="save",
        method="POST",
        pk=100,
        route="inventory:count_detail",
        extra=None,
    ):
        data = {"action": action}
        data.update(extra or {})

        if method == "POST":
            request = self.factory.post("/test/", data)
        else:
            request = self.factory.generic(method, "/test/")

        request.user = self.actor

        request.resolver_match = SimpleNamespace(
            view_name=route,
            kwargs={"pk": pk},
        )

        return request

    def resolve(self, **kwargs):
        return resolve_stock_count_request_access(
            self.request(**kwargs)
        )

    def assert_actions(self, expected):
        kwargs = self.combined.call_args.kwargs

        self.assertEqual(
            tuple(c.action for c in kwargs["contracts"]),
            expected,
        )

        self.assertEqual(kwargs["page_key"], "inventory.counts")
        self.assertEqual(kwargs["business_id"], 20)
        self.assertEqual(kwargs["branch_id"], 10)

    def test_save_requires_update(self):
        self.assertTrue(self.resolve(action="save").granted)
        self.assert_actions(("update",))

    def test_apply_requires_update_and_apply(self):
        self.assertTrue(self.resolve(action="apply").granted)
        self.assert_actions(("update", "apply"))

    def test_cancel_requires_cancel(self):
        self.assertTrue(self.resolve(action="cancel").granted)
        self.assert_actions(("cancel",))

    def test_unknown_operation_denied(self):
        self.assertFalse(self.resolve(action="delete").granted)
        self.counts.assert_not_called()

    def test_empty_operation_denied(self):
        self.assertFalse(self.resolve(action="").granted)
        self.counts.assert_not_called()

    def test_ambiguous_operation_denied(self):
        self.assertFalse(
            self.resolve(action=["save", "apply"]).granted
        )
        self.counts.assert_not_called()

    def test_duplicate_operation_denied(self):
        self.assertFalse(
            self.resolve(action=["apply", "apply"]).granted
        )

    def test_applied_count_denied(self):
        self.count.status = StockCount.Status.APPLIED

        self.assertFalse(self.resolve(action="apply").granted)
        self.combined.assert_not_called()

    def test_cancelled_count_denied(self):
        self.count.status = StockCount.Status.CANCELLED

        self.assertFalse(self.resolve(action="save").granted)
        self.combined.assert_not_called()

    def test_unknown_status_denied(self):
        self.count.status = "unknown"

        self.assertFalse(self.resolve().granted)

    def test_missing_record_denied(self):
        self.counts.return_value.first.return_value = None

        self.assertFalse(self.resolve().granted)
        self.combined.assert_not_called()

    def test_record_query_is_workspace_scoped(self):
        self.resolve()

        self.counts.assert_called_once_with(
            pk=100,
            warehouse__is_active=True,
            warehouse__store_id=10,
            warehouse__store__is_active=True,
            warehouse__store__business_entity_id=20,
            warehouse__store__business_entity__is_active=True,
        )

    def test_invalid_count_items_denied(self):
        self.items.return_value.filter.return_value.exists.return_value = True

        decision = self.resolve(action="apply")

        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "invalid_count_items")
        self.combined.assert_not_called()

    def test_invalid_record_ids_denied(self):
        for pk in (None, True, 0, -1, "100", 2**63):
            with self.subTest(pk=pk):
                self.assertFalse(self.resolve(pk=pk).granted)

        self.counts.assert_not_called()

    def test_get_denied(self):
        self.assertFalse(self.resolve(method="GET").granted)
        self.counts.assert_not_called()

    def test_put_denied(self):
        self.assertFalse(self.resolve(method="PUT").granted)

    def test_anonymous_denied(self):
        self.actor.is_authenticated = False

        self.assertFalse(self.resolve().granted)
        self.workspace.assert_not_called()

    def test_inactive_actor_denied(self):
        self.actor.is_active = False

        self.assertFalse(self.resolve().granted)

    def test_platform_administrator_denied(self):
        self.actor.is_superuser = True

        self.assertFalse(self.resolve().granted)

    def test_django_staff_denied(self):
        self.actor.is_staff = True

        self.assertFalse(self.resolve().granted)

    def test_missing_workspace_denied(self):
        self.workspace.return_value = None

        self.assertFalse(self.resolve().granted)
        self.counts.assert_not_called()

    def test_workspace_without_business_denied(self):
        self.branch.business_entity_id = None

        self.assertFalse(self.resolve().granted)

    def test_unsynchronized_route_denied(self):
        self.routes.return_value.exists.return_value = False

        self.assertFalse(self.resolve().granted)
        self.counts.assert_not_called()

    def test_unknown_route_denied(self):
        self.assertFalse(
            self.resolve(route="inventory:adjust").granted
        )

    def test_missing_route_denied(self):
        request = self.request()
        request.resolver_match = None

        self.assertFalse(
            resolve_stock_count_request_access(request).granted
        )

    def test_submitted_scope_ignored(self):
        self.assertTrue(
            self.resolve(
                extra={
                    "business_id": 999,
                    "branch_id": 999,
                    "warehouse_id": 999,
                },
            ).granted
        )

        self.assert_actions(("update",))

    def test_submitted_status_ignored(self):
        self.count.status = StockCount.Status.APPLIED

        self.assertFalse(
            self.resolve(
                extra={"status": "open"},
            ).granted
        )

    def test_combined_denial_preserved(self):
        self.combined.return_value = GrantDecision(
            False,
            "individual_action_deny",
        )

        decision = self.resolve(action="apply")

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "individual_action_deny",
        )
