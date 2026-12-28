from contextlib import nullcontext
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.stores.business_workspace_session import Workspace
from apps.stores.models import BusinessEntity, POSTerminal, Store
from . import collections
from .models import CashCollection, CashierShift


@override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, ERP_STORE_SALES_READ_ENABLED=True,
                   ERP_STORE_POS_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
class CollectionTests(TestCase):
    """Exercise real persistence and views with the MySQL lock boundary isolated."""

    def setUp(self):
        self.owner, self.cashier, self.collector = [
            User.objects.create(username=name, email=name + "@example.org")
            for name in ("owner", "cashier", "collector")]
        self.business = BusinessEntity.objects.create(code="B", business_name="Shop", primary_owner=self.owner)
        self.store = Store.objects.create(business_entity=self.business, code="A", name="North")
        self.terminal = POSTerminal.objects.create(store=self.store, code="01", name="Till")
        self.shift = CashierShift.objects.create(
            store=self.store, terminal=self.terminal, cashier=self.cashier, closed_by=self.cashier,
            closed_at=timezone.now(), active=None, opening=100, counted=100, retained=20)
        self.scope = Workspace(self.business.pk, self.store.pk, "current")
        self.url = reverse("sales:cash_collections")
        self.row = CashCollection.objects.create(shift=self.shift, business=self.business,
                                                 recipient=self.collector, expected=80)
        self.payload = dict(collection=self.row.pk, received="80.00", revision="current", confirm="yes")
        self.client.force_login(self.collector)
        self.workspace = self.mock("current_workspace", return_value=self.scope)
        self.access = self.mock("authorized", return_value=True)
        self.mock("can_monitor", side_effect=lambda user, business: user.pk == business.primary_owner_id)
        self.mock("coordinated_runtime_transaction", return_value=nullcontext(self.business))

    def mock(self, name, **kwargs):
        replacement = patch.object(collections, name, **kwargs)
        self.addCleanup(replacement.stop)
        return replacement.start()

    def test_recipient_list_requires_grant_and_separation(self):
        choices = collections.recipients(self.scope, self.store, self.shift, self.cashier)
        self.assertEqual(choices, [self.owner])
        self.assertFalse(collections.recipients(self.scope, self.store, self.shift, self.owner))
        self.assertFalse(collections.recipients(self.scope, self.store, self.shift, self.cashier, "Owner"))
        self.owner.is_active = False
        self.owner.save()
        self.assertFalse(collections.recipients(self.scope, self.store, self.shift, self.cashier))

    def test_match_final_and_notification_cleared(self):
        self.assertEqual(collections.notification(self.collector, self.business, self.scope, False), 1)
        self.assertContains(self.client.get(self.url), "Confirm physical count")
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 302)
        self.assertEqual(self.client.post(self.url, dict(self.payload, received="81", note="redo")).status_code, 409)
        self.row.refresh_from_db()
        self.assertEqual(self.row.received, 80)
        self.assertIsNotNone(self.row.acknowledged_at)
        self.assertFalse(collections.notification(self.collector, self.business, self.scope, False))
        self.assertContains(self.client.get(self.url, {"status": "matched"}), "80.00")

    def test_difference_needs_reason_and_preserves_shift(self):
        for bad in ({"received": "-1"}, {"received": "3.111"}, {"received": "0"}, {"confirm": "no"}):
            self.assertEqual(self.client.post(self.url, dict(self.payload, **bad)).status_code, 400)
        self.assertEqual(self.client.post(self.url, dict(self.payload, received="79.95", note="Short count")).status_code, 302)
        self.row.refresh_from_db()
        self.shift.refresh_from_db()
        self.assertEqual(self.row.difference, Decimal("-0.05"))
        self.assertEqual(self.shift.retained, 20)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.url, {"status": "difference"}), "Short count")

    def test_stale_revoked_other_branch_and_nonrecipient(self):
        self.assertEqual(self.client.post(self.url, dict(self.payload, revision="old")).status_code, 403)
        self.access.return_value = False
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 403)
        self.access.return_value = True
        self.workspace.return_value = Workspace(self.business.pk, self.store.pk + 1, "current")
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 404)
        self.workspace.return_value = self.scope
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.url), "collector")
        self.assertNotContains(self.client.get(self.url), "Confirm physical count")
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 404)
        self.row.refresh_from_db()
        self.assertIsNone(self.row.received)

    def test_preview_does_not_assign_and_close_keeps_only_float(self):
        import json
        from uuid import uuid4
        from django.test import RequestFactory
        from . import shifts
        from .models import ShiftPolicy

        ShiftPolicy.objects.create(business=self.business, enabled=True)
        shift = CashierShift.objects.create(store=self.store, terminal=self.terminal, cashier=self.cashier, opening=125)
        self.mock("authorized", return_value=False)
        self.enterContext(patch.object(shifts, "get_owned_terminal", return_value=(self.terminal, None)))
        self.enterContext(patch.object(shifts.store_pos, "permitted", return_value=True))
        release = self.enterContext(patch.object(shifts, "release_terminal", return_value=True))

        class Session(dict):
            session_key = "demo"

        def send(action, **fields):
            request = RequestFactory().post("/", {"action": action, "shift": shift.pk, **fields},
                                            content_type="application/json")
            request.user = self.cashier
            request.session = Session()
            request.shift_workspace = self.scope
            request.pos_store = self.store
            response = shifts.dispatch(request)
            self.assertEqual(response.status_code, 200, response.content)
            return json.loads(response.content)

        state = send("begin_close", version="0-0")
        self.assertEqual(state["recipients"], [{"id": str(self.owner.pk), "name": self.owner.username}])
        fields = dict(key=str(uuid4()), version=state["version"], amount="125", mode="retain", portion="25",
                      recipient=str(self.owner.pk), ack=True)
        self.assertEqual(send("review_close", **fields)["recipient"], "owner")
        self.assertFalse(CashCollection.objects.filter(shift=shift).exists())
        result = send("shift_close", **fields)
        release.assert_called_once()
        self.assertEqual(Decimal(result["handover"]["balance"]), 25)
        collection = CashCollection.objects.get(shift=shift)
        self.assertEqual(collection.expected, 100)
        self.assertEqual(collection.recipient, self.owner)
        self.assertIsNone(collection.received)
