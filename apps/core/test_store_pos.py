from io import StringIO
from uuid import uuid4

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.inventory.models import StockReservation
from apps.sales.models import Sale, SuspendedSale
from .action_registry import SALES, SALES_ACTIONS
from apps.stores.models import POSTerminal
from . import test_inventory_overview_pilot as fixtures
from .entitlements import deployment_catalog, required_modules
from .models import CapabilityAction, ModuleResource, PageRoute, RegisteredPage, ResourceCapability
from .store_pos import BY_KEY, PAGE, POS, POS_ACTIONS


@override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, ERP_STORE_SALES_READ_ENABLED=True,
                   ERP_STORE_POS_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
class StorePosTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.plan.modules.add(*required_modules(POS, deployment_catalog()))
        self.terminal = POSTerminal.objects.create(store=self.branch, code="01", name="Main till")
        self.other_till = POSTerminal.objects.create(store=self.sibling, code="02", name="Second till")
        self.pos_page, _ = RegisteredPage.objects.update_or_create(
            key=PAGE, defaults={"module_id": POS, "label": "POS Terminal", "is_active": True})
        for name in BY_KEY[PAGE].routes:
            PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": self.pos_page})
        self.caps = {}
        for contract in POS_ACTIONS:
            resource, _ = ModuleResource.objects.get_or_create(
                module_id=POS, code=contract.resource, defaults={"name": "Terminal"})
            action, _ = CapabilityAction.objects.get_or_create(
                code=contract.action, defaults={"name": contract.action})
            self.caps[contract.action], _ = ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
        self.client.force_login(self.staff)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})
        self.pos = reverse("sales:pos")
        self.headers = {}
        self.data = {"key": str(uuid4()), "items": [{"variant_id": self.variant.pk, "quantity": 1}],
                     "payments": [{"method": "cash", "amount": "100.00"}]}

    def allow(self, code):
        return JobPositionCapability.objects.create(position=self.position, capability=self.caps[code])

    def post(self, name, data):
        return self.client.post(reverse("sales:api_" + name), data, content_type="application/json", **self.headers)

    def open_pos(self):
        self.page_access = JobPositionPageAccess.objects.create(
            position=self.position, page=self.pos_page, is_allowed=True)
        self.allow("view")
        response = self.client.get(self.pos)
        self.assertEqual(response.status_code, 200)
        self.headers["HTTP_X_POS_WORKSPACE"] = response.context["config"]["workspaceRevision"]
        return response

    def acquire(self):
        response = self.post("terminal_acquire", {"terminal_id": self.terminal.pk})
        self.assertEqual(response.status_code, 200)
        self.headers.update(HTTP_X_POS_TERMINAL=str(self.terminal.pk), HTTP_X_POS_LEASE=response.json()["token"])

    def start_count(self, close):
        result = self.post("shift", dict(action="begin_close", shift=close["shift"], version=close["version"]))
        self.assertEqual(result.status_code, 200, result.content[:240])
        self.assertTrue(result.json()["closing"])
        close["version"] = result.json()["version"]

    def test_help_follows_subscription_and_pos_permissions(self):
        url = reverse("core:help_center") + "?app=store"
        self.assertNotContains(self.client.get(url), "How do I start a shift?")
        self.open_pos()
        page = self.client.get(url)
        self.assertContains(page, "How do I start a shift?")
        self.assertContains(page, "Account and workspace")
        self.assertEqual(page.context["selected_app"], "store")
        self.assertNotContains(page, "How profitable is a weighed item?")
        self.assertNotContains(page, "Time &amp; Attendance")
        self.plan.modules.remove(POS)
        self.assertNotContains(self.client.get(url), "How do I start a shift?")

    def test_cash_payout_requires_approval_and_current_drawer(self):
        from decimal import Decimal
        from django.utils import timezone
        from apps.sales.models import CashierShift, CashRefund, ReturnRequest, SaleReturn, ShiftEvent, ShiftPolicy
        from apps.sales.shifts import reading

        self.open_pos()
        self.acquire()
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        prior = CashierShift.objects.create(store=self.branch, terminal=self.terminal, cashier=self.owner,
                                             opening=100, active=None, closed_at=timezone.now(),
                                             summary={"Expected cash": "100.00"})
        current = CashierShift.objects.create(store=self.branch, terminal=self.terminal, cashier=self.staff, opening=50)
        self.headers["HTTP_X_POS_SHIFT"] = str(current.pk)

        def create(number, amount, other=False, method="cash"):
            store = self.sibling if other else self.branch
            sale = Sale.objects.create(store=store, warehouse=self.sibling_warehouse if other else self.warehouse,
                                       cashier=self.owner, shift=None if other else prior,
                                       subtotal=amount, total=amount, number=number)
            result = SaleReturn.objects.create(sale=sale, number="R-" + number, reason="Exchange",
                                               refund_method=method, refund_amount=amount, created_by=self.owner)
            ReturnRequest.objects.create(sale=sale, requester=self.staff, method=method, amount=amount,
                                         reviewer=self.owner, decided=timezone.now(), lines=[], result=result)
            return CashRefund.objects.create(returned=result, store=store)

        target = create("LOCAL", "12.50")
        outside = create("OTHER", "12.50", other=True)
        digital = create("DIGITAL", "12.50", method="gcash")
        state = self.post("shift", {"action": "status"}).json()
        self.assertEqual(state["refunds"], [])
        data = dict(action="cash_refund", refund=target.pk, shift=current.pk, key=str(uuid4()),
                    version=state["version"], amount="12.50", ack=True)
        self.assertEqual(self.post("shift", data).status_code, 403)
        from apps.stores.business_workspace_session import KEY
        feed = reverse("core:notifications")
        query = {"actions": 1, "revision": self.client.session[KEY]["revision"]}
        self.assertNotContains(self.client.get(feed, query), "Pay approved cash refunds")
        self.allow("cash_refund")
        self.assertContains(self.client.get(feed, query), "Pay approved cash refunds")
        rows = self.post("shift", {"action": "status"}).json()["refunds"]
        self.assertEqual([r["number"] for r in rows], ["R-LOCAL"])
        insufficient = create("LARGE", "65.00")
        for change in [dict(amount="11.00"), dict(ack=False), dict(refund=outside.pk), dict(refund=digital.pk),
                       dict(refund=insufficient.pk, amount="65.00")]:
            self.assertEqual(self.post("shift", dict(data, **change)).status_code, 400)
        self.assertFalse(ShiftEvent.objects.exists())
        self.headers["HTTP_X_POS_SHIFT"] = str(prior.pk)
        self.assertEqual(self.post("shift", data).status_code, 403)
        self.headers["HTTP_X_POS_SHIFT"] = str(current.pk)
        result = self.post("shift", data)
        self.assertEqual(result.status_code, 200, result.content[:200])
        target.refresh_from_db()
        self.assertEqual(target.event.shift, current)
        self.assertEqual(target.event.actor, self.staff)
        self.assertEqual(target.returned.payout_status, "Paid from drawer")
        self.assertEqual(Decimal(reading(current)["Expected cash"]), Decimal("37.50"))
        self.assertEqual(Decimal(reading(current)["Cash refunds"]), Decimal("12.50"))
        self.assertEqual(Decimal(reading(current)["Cash out"]), 0)
        prior.refresh_from_db()
        self.assertEqual(prior.summary, {"Expected cash": "100.00"})
        retry = dict(data, version=result.json()["version"], key=str(uuid4()))
        self.assertEqual(self.post("shift", retry).status_code, 400)
        self.assertEqual(ShiftEvent.objects.count(), 1)
        self.allow("shift_close")
        self.start_count(retry)
        self.assertEqual(self.post("shift", retry).status_code, 400)

    def test_owner_daily_sales_and_alerts(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.sales.models import CashierShift, DrawerPickup, Payment, SaleReturn, CashCollection

        owner, revision, _ = self.pickup_owner()
        url = reverse("sales:live_pos")
        params = {"view": "sales", "branch": self.branch.pk}
        now = timezone.now()
        start = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)

        def sale(total, other=False):
            return Sale.objects.create(store=self.sibling if other else self.branch,
                                       warehouse=self.sibling_warehouse if other else self.warehouse,
                                       terminal=self.other_till if other else self.terminal,
                                       cashier=self.staff, subtotal=total, total=total)

        earlier = sale(55)
        current = sale(100)
        sale(900, other=True)
        Sale.objects.filter(pk=earlier.pk).update(created_at=start - timedelta(microseconds=1))
        Sale.objects.filter(pk=current.pk).update(created_at=start)
        Payment.objects.create(sale=current, method="cash", amount=60, tendered=100)
        Payment.objects.create(sale=current, method="gcash", amount=40)
        SaleReturn.objects.create(sale=earlier, refund_amount=20, reason="test")
        closed = CashierShift.objects.create(terminal=self.terminal, store=self.branch, cashier=self.staff,
                                            opening=5, active=None, closed_at=now, summary={"Variance": "-5.00"})
        collection = CashCollection.objects.create(business=self.business, shift=closed, expected=5, recipient=self.owner)
        active = CashierShift.objects.create(terminal=self.terminal, store=self.branch, cashier=self.staff, opening=10)
        CashierShift.objects.filter(pk=active.pk).update(opened_at=now - timedelta(hours=12))
        DrawerPickup.objects.create(terminal=self.terminal, source=active, collector=self.owner, standalone=False)
        series = self.invoice_range("branch", 1, 100)
        series.next_number = 86
        series.save()
        with self.settings(ERP_INVOICE_BUSINESS_IDS={self.business.pk}):
            result = owner.get(url, params)
            self.assertContains(result, "15 left")
            self.assertContains(result, "85% used")
            self.assertContains(result, "12+ hours")
            self.assertContains(result, "Short")
            self.assertContains(result, "Collection requested")
            self.assertContains(result, "1 awaiting receipt")
            self.assertEqual(result.context["totals"][0][1], dict(count=1, gross=100, refunds=20, net=80,
                                                                   methods=[("Cash", 60), ("GCash", 40)]))
            series.refresh_from_db()
            self.assertEqual(series.next_number, 86)
        collection.received, collection.acknowledged_at = 4, now
        collection.save()
        partial = owner.get(url, dict(params, group="terminal"), HTTP_X_POS_WORKSPACE=revision)
        self.assertContains(partial, "1 to investigate")
        self.assertNotContains(partial, "pos-panel")
        self.assertEqual(partial.context["performance"][0]["net"], 80)
        all_stores = owner.get(url, {"view": "sales", "group": "cashier"})
        self.assertEqual(all_stores.context["performance"][0]["net"], 980)
        self.assertEqual(owner.get(url, dict(params, group="bogus")).status_code, 403)
        self.assertEqual(owner.get(url, dict(params, branch=999999)).status_code, 403)
        JobPositionPageAccess.objects.create(position=self.position, page=self.pos_page, is_allowed=True)
        self.allow("branch_history")
        self.assertEqual(self.client.get(url, params).status_code, 403)

    def test_daily_invoice_thresholds_and_empty_sales(self):
        owner, revision, _ = self.pickup_owner()
        url = reverse("sales:live_pos")
        params = {"view": "sales", "branch": self.branch.pk}
        with self.settings(ERP_INVOICE_BUSINESS_IDS={self.business.pk}):
            series = self.invoice_range("taxpayer", 501, 600)
            series.warning_threshold_1 = 60
            series.next_number = 560
            series.save()
            fresh = owner.get(url, params)
            self.assertContains(fresh, "No POS sales or returns today")
            self.assertEqual(fresh.context["alert_count"], 0)
            for number, level in ((561, 60), (596, 95)):
                series.next_number = number
                series.save()
                result = owner.get(url, params, HTTP_X_POS_WORKSPACE=revision)
                self.assertContains(result, f"{level}% used")
                self.assertContains(result, "Business-wide")
            series.next_number, series.status = 601, "exhausted"
            series.save()
            self.assertContains(owner.get(url, params), "Exhausted")
            self.invoice_range("taxpayer", 601, 700)
            self.assertEqual(owner.get(url, params).context["alert_count"], 0)

    def test_live_pos_access_refresh_and_cash(self):
        from apps.sales.models import CashierShift, DrawerPickup
        from apps.stores.models import POSTerminalLease
        from apps.stores.business_workspace_session import KEY

        url = reverse("sales:live_pos")
        owner, revision, _ = self.pickup_owner()
        shift = CashierShift.objects.create(terminal=self.terminal, store=self.branch, cashier=self.staff, opening=200)
        shift.events.create(actor=self.staff, operation="cash_in", key=uuid4(), amount=25)
        DrawerPickup.objects.create(terminal=self.terminal, source=shift, collector=self.owner, standalone=False)
        result = owner.get(url)
        self.assertContains(result, "Second till")
        self.assertContains(result, "Requested")
        self.assertContains(result, "225.00")
        self.assertEqual(result.context["counts"], {"total": 2, "opened": 1, "pickups": 1})
        shift.events.create(actor=self.staff, operation="begin_close", key=uuid4(), amount=0)
        partial = owner.get(url, {"branch": self.branch.pk}, HTTP_X_POS_WORKSPACE=revision)
        self.assertContains(partial, "Reconciling")
        self.assertNotContains(partial, "Second till")
        self.assertNotContains(partial, "pos-panel")
        self.assertEqual(owner.get(url, HTTP_X_POS_WORKSPACE="stale").status_code, 403)
        self.assertEqual(owner.get(url, {"branch": "999999"}).status_code, 403)
        self.assertEqual(self.client.get(url).status_code, 403)
        JobPositionPageAccess.objects.create(position=self.position, page=self.pos_page, is_allowed=True)
        grant = self.allow("branch_history")
        self.assertContains(self.client.get(reverse("stores:business_workspace_home")), url)
        self.assertContains(self.client.get(url), "Main till")
        self.assertNotContains(self.client.get(url), "Second till")
        self.assertEqual(self.client.get(url, {"branch": self.sibling.pk}).status_code, 403)
        grant.delete()
        self.assertEqual(self.client.get(url, HTTP_X_POS_WORKSPACE=self.client.session[KEY]["revision"]).status_code, 403)
        self.assertFalse(POSTerminalLease.objects.exists())

    def test_activity_history_filters_and_read_only_branch_access(self):
        from django.utils import timezone
        from apps.sales.models import CashierShift, ShiftEvent, ShiftPolicy
        from apps.stores.models import POSTerminalLease
        from apps.stores.business_workspace_session import KEY

        url = reverse("sales:drawer_activity")
        monitor = reverse("sales:cash_drawers")
        owner, _, _ = self.pickup_owner()
        now = timezone.now()

        def closed(till, cashier):
            return CashierShift.objects.create(terminal=till, store=till.store, cashier=cashier,
                                               active=None, opening=200, closed_at=now, closed_by=cashier,
                                               summary={"Variance": "-1.00"})

        for _ in range(11):
            closed(self.terminal, self.staff)
        last = closed(self.terminal, self.owner)
        sibling = closed(self.other_till, self.owner)
        for i in range(12):
            last.events.create(actor=self.owner, operation="cash_in", key=uuid4(), amount=i+1, note=f"entry-{i}")
        ShiftEvent.objects.filter(shift=last).update(created_at=now)
        sibling.events.create(actor=self.owner, operation="cash_out", key=uuid4(), amount=5, note="Other branch")
        dashboard = owner.get(monitor, {"branch": self.branch.pk, "activity": "cash_in"})
        self.assertEqual(len(dashboard.context["rows"][0]["history"]), 3)
        self.assertEqual(dashboard.context["records"][0].note, "entry-11")
        self.assertContains(dashboard, "event_page=2")
        self.assertNotContains(dashboard, "Other branch")
        self.assertContains(owner.get(monitor, {"branch": self.branch.pk, "event_page": 2}), "entry-0")
        events = dict(tab="events", activity="cash_in", operator=self.owner.username, shift=last.pk,
                      start=timezone.localdate(now), end=timezone.localdate(now), size=25)
        self.assertEqual(owner.get(url, events).context["records"].paginator.count, 12)
        self.assertContains(owner.get(url, {"start": "2026-11-01", "end": "2026-10-01"}), "end date")
        self.assertEqual(owner.get(url, {"branch": self.sibling.pk}).context["records"][0].pk, sibling.pk)
        self.assertEqual(owner.get(url, {"status": "closed", "terminal": self.terminal.pk,
                                        "cashier": self.staff.username}).context["records"].paginator.count, 11)
        self.assertEqual(self.client.get(url).status_code, 403)
        JobPositionPageAccess.objects.create(position=self.position, page=self.pos_page, is_allowed=True)
        grant = self.allow("branch_history")
        self.assertContains(self.client.get(reverse("stores:business_workspace_home")), url)
        self.assertEqual(self.client.get(self.pos).status_code, 403)
        self.assertEqual(self.client.get(monitor).status_code, 403)
        self.assertEqual(self.client.get(url, events).context["records"].paginator.count, 12)
        self.assertEqual(self.client.get(url, {"branch": self.sibling.pk}).status_code, 403)
        self.assertNotContains(self.client.get(url, {"tab": "events"}), "Other branch")
        self.assertEqual(self.client.post(url).status_code, 405)
        self.assertFalse(POSTerminalLease.objects.exists())
        grant.delete()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow("view")
        self.allow("shift_read")
        self.assertEqual(self.client.get(url).context["records"].paginator.count, 11)
        self.assertEqual(self.client.get(url, {"tab": "events", "shift": last.pk}).context["records"].paginator.count, 0)
        self.assertEqual(self.client.get(url, {"cashier": self.owner.username}).status_code, 403)
        self.assertEqual(self.client.session[KEY]["branch_id"], self.branch.pk)
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        self.headers["HTTP_X_POS_WORKSPACE"] = self.client.session[KEY]["revision"]
        self.acquire()
        state = self.post("shift", {"action": "status"}).json()
        self.assertEqual(state["history_url"], url)
        self.assertEqual(len(state["history"]), 3)
        self.assertTrue(all(row["cashier"] == self.staff.username for row in state["history"]))

    def test_shift_permissions_and_cash_cycle(self):
        from decimal import Decimal
        from apps.sales.models import CashierShift, ShiftEvent, ShiftPolicy

        self.allow("checkout")
        self.open_pos()
        self.assertEqual(self.post("shift", {"action": "status"}).status_code, 403)
        self.acquire()
        self.assertFalse(self.post("shift", {"action": "status"}).json()["enabled"])
        self.assertEqual(self.post("shift", {"action": "enable"}).status_code, 403)
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        self.assertEqual(self.post("checkout", self.data).status_code, 400)
        self.assertFalse(Sale.objects.exists())
        opening = dict(action="shift_open", ack=True, reference="first", amount="200.00", key=str(uuid4()))
        self.assertEqual(self.post("shift", opening).status_code, 403)
        self.allow("shift_open")
        result = self.post("shift", opening)
        self.assertEqual(result.status_code, 200, result.content[:300])
        state = result.json()
        self.assertTrue(state["mine"])
        self.assertEqual(self.post("shift", opening).status_code, 400)
        self.assertEqual(self.post("checkout", self.data).status_code, 400)
        self.headers["HTTP_X_POS_SHIFT"] = str(state["shift"])
        move = dict(action="cash_in", amount="25", note="Float", key=str(uuid4()),
                    shift=state["shift"], version=state["version"])
        self.assertEqual(self.post("shift", move).status_code, 403)
        self.allow("cash_in")
        self.assertEqual(self.post("shift", dict(move, amount="0.001")).status_code, 400)
        self.assertEqual(self.post("shift", dict(move, note="")).status_code, 400)
        state = self.post("shift", move).json()
        self.assertEqual(self.post("shift", dict(move, version=state["version"])).status_code, 400)
        self.allow("cash_out")
        draw = dict(move, key=str(uuid4()), action="cash_out", amount="300", version=state["version"])
        self.assertEqual(self.post("shift", draw).status_code, 400)
        state = self.post("shift", dict(draw, amount="15.25")).json()
        self.assertEqual(ShiftEvent.objects.count(), 3)
        self.assertEqual(self.post("checkout", self.data).status_code, 200)
        sale = Sale.objects.get()
        self.assertEqual(sale.shift_id, state["shift"])
        self.assertTrue(self.post("checkout", self.data).json()["duplicate"])
        expected = Decimal("209.75") + sale.total
        owner, _, _ = self.pickup_owner()
        live = owner.get(reverse("sales:live_pos"), {"branch": self.branch.pk}).context["page"][0]
        self.assertEqual(live.cash, sale.total)
        self.assertEqual(Decimal(live.expected), expected)
        reading = dict(action="shift_read", shift=state["shift"], version=state["version"])
        self.assertEqual(self.post("shift", reading).status_code, 403)
        self.allow("shift_read")
        self.assertEqual(self.post("shift", reading).status_code, 400)
        reading["version"] = self.post("shift", {"action": "status"}).json()["version"]
        report = self.post("shift", reading).json()["report"]
        self.assertEqual(Decimal(report["Expected cash"]), expected)
        close = dict(reading, action="shift_close", mode="leave", ack=True, amount=str(expected - 5), key=str(uuid4()))
        self.assertEqual(self.post("shift", close).status_code, 403)
        self.allow("shift_close")
        self.assertEqual(self.post("shift", close).status_code, 400)
        self.assertEqual(self.post("terminal_release", dict(terminal_id=self.terminal.pk,
                         token=self.headers["HTTP_X_POS_LEASE"])).status_code, 409)
        self.start_count(close)
        self.assertTrue(self.post("shift", {"action": "status"}).json()["closing"])
        self.assertEqual(self.post("checkout", dict(self.data, key=str(uuid4()))).status_code, 400)
        self.assertEqual(self.post("shift", dict(move, version=close["version"], key=str(uuid4()))).status_code, 400)
        self.assertEqual(Sale.objects.count(), 1)
        original = dict(close)
        resumed = self.post("shift", dict(close, action="cancel_close")).json()
        self.assertFalse(resumed["closing"])
        close["version"] = resumed["version"]
        self.start_count(close)
        self.assertEqual(self.post("shift", original).status_code, 400)
        preview = self.post("shift", dict(close, action="review_close")).json()
        self.assertEqual(Decimal(preview["preview"]["Variance"]), -5)
        self.assertTrue(CashierShift.objects.get().active)
        state = self.post("shift", close).json()
        self.assertIsNone(state["shift"])
        self.assertEqual(state["closed"]["id"], sale.shift_id)
        self.assertEqual(Decimal(state["history"][0]["summary"]["Variance"]), -5)
        self.assertIsNotNone(CashierShift.objects.get().closed_at)
        from apps.stores.models import POSTerminalLease
        self.assertFalse(POSTerminalLease.objects.filter(terminal=self.terminal).exists())
        self.assertNotIn("pos_terminal_token", self.client.session)
        self.assertEqual(self.post("checkout", dict(self.data, key=str(uuid4()))).status_code, 403)
        self.assertEqual(self.post("shift", close).status_code, 403)
        self.acquire()
        self.assertEqual(self.post("shift", dict(opening, key=str(uuid4()), reference=state["handover"]["reference"])).status_code, 200)
        self.assertEqual(self.post("checkout", dict(self.data, key=str(uuid4()))).status_code, 400)

    def test_terminal_readings_reconcile_each_sale_before_close(self):
        from decimal import Decimal
        from django.utils import timezone
        from apps.sales.models import CashierShift, Payment, TerminalReading

        self.client.force_login(self.owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        url = reverse("sales:terminal_readings", args=[self.terminal.pk])
        shift = CashierShift.objects.create(terminal=self.terminal, store=self.branch, cashier=self.staff,
                                            opening=0, counted=20, retained=0, active=None, closed_at=timezone.now())
        first, second = [
            Sale.objects.create(terminal=self.terminal, store=self.branch, warehouse=self.warehouse,
                                shift=shift, cashier=self.staff, number=number, total=10, subtotal=10)
            for number in ("A-1", "A-2")
        ]
        payment = Payment.objects.create(sale=first, method="cash", amount=20)
        page = self.client.get(url)
        data = dict(revision=page.context["revision"], snapshot=page.context["signature"], kind="Z", confirm="yes")
        self.assertEqual(self.client.post(url, data).status_code, 409)
        self.assertFalse(TerminalReading.objects.exists())
        self.assertContains(page, "2 sales with payment discrepancies")
        payment.amount = 10
        payment.save()
        page = self.client.get(url)
        self.assertEqual(Decimal(page.context["data"]["sales"]), 20)
        self.assertEqual(Decimal(page.context["data"]["rows"][0]["sales"]), 20)
        self.assertContains(page, "1 sale with payment discrepancies")
        self.assertEqual(self.client.post(url, dict(data, kind="X")).status_code, 302)
        self.assertContains(self.client.get(reverse("sales:reading_copy", args=[TerminalReading.objects.get().pk])),
                            "1 sale with payment discrepancies")
        Payment.objects.create(sale=second, method="cash", amount=10)
        self.assertEqual(self.client.post(url, data).status_code, 409)
        data["snapshot"] = self.client.get(url).context["signature"]
        self.assertEqual(self.client.post(url, data).status_code, 302)

    def test_terminal_readings_snapshot_close_and_preserve_custody(self):
        from decimal import Decimal
        from django.test import Client
        from django.utils import timezone
        from apps.sales.models import CashierShift, Payment, ShiftEvent, TerminalReading
        from apps.sales.shifts import handover
        from apps.stores.models import POSTerminalLease

        self.open_pos()
        self.acquire()
        url = reverse("sales:terminal_readings", args=[self.terminal.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        owner = Client()
        owner.force_login(self.owner)
        owner.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        lease = POSTerminalLease.objects.values().get(terminal=self.terminal)
        self.assertContains(owner.get(url), "No tracked shifts")
        first = CashierShift.objects.create(terminal=self.terminal, store=self.branch, cashier=self.owner,
                                            opening=100, retained=100, counted=125, active=None,
                                            closed_at=timezone.now(), summary={"Variance": "-5.00"})
        second = CashierShift.objects.create(terminal=self.terminal, store=self.branch, cashier=self.staff,
                                             opening=100, previous=first, received=100)
        sibling = CashierShift.objects.create(terminal=self.other_till, store=self.sibling,
                                             cashier=self.staff, opening=65)
        for row, cash, card in ((first, 30, 10), (second, 20, 5)):
            sale = Sale.objects.create(terminal=self.terminal, store=self.branch, warehouse=self.warehouse,
                                       shift=row, cashier=row.cashier, number=f"Z-{row.pk}",
                                       total=cash + card, subtotal=cash + card)
            Payment.objects.create(sale=sale, method="cash", amount=cash, tendered=100)
            Payment.objects.create(sale=sale, method="credit_card", amount=card)
        ShiftEvent.objects.create(shift=second, operation="cash_refund", amount=7, actor=self.staff, key=uuid4())
        page = owner.get(url)
        self.assertContains(page, "Close all active shifts first")
        data = dict(revision=page.context["revision"], snapshot=page.context["signature"], kind="Z", confirm="yes")
        self.assertEqual(owner.post(url, data).status_code, 409)
        self.assertEqual(owner.post(url, dict(data, kind="X")).status_code, 302)
        saved = TerminalReading.objects.get()
        self.assertEqual(saved.kind, "X")
        self.assertEqual(Decimal(saved.snapshot["sales"]), 65)
        self.assertEqual(Decimal(saved.snapshot["net_cash"]), 43)
        self.assertEqual(Decimal(saved.snapshot["payments"]["Credit card"]), 15)
        self.assertFalse(saved.shifts.exists())
        self.assertEqual(POSTerminalLease.objects.values().get(terminal=self.terminal), lease)
        second.active = None
        second.counted = 115
        second.retained = 80
        second.closed_at = timezone.now()
        second.summary = {"Variance": "2.00"}
        second.save()
        self.assertEqual(owner.post(url, data).status_code, 409)
        data["snapshot"] = owner.get(url).context["signature"]
        self.assertEqual(owner.post(url, dict(data, confirm="no")).status_code, 403)
        self.assertEqual(owner.post(url, dict(data, revision="stale")).status_code, 403)
        response = owner.post(url, data)
        self.assertEqual(response.status_code, 302)
        report = TerminalReading.objects.get(kind="Z")
        self.assertEqual(report.shifts.count(), 2)
        self.assertEqual(Decimal(report.snapshot["variance"]), -3)
        self.assertEqual(Decimal(report.snapshot["collected"]), 60)
        self.assertEqual(Decimal(report.snapshot["short"]), 5)
        self.assertEqual(Decimal(report.snapshot["over"]), 2)
        self.assertContains(owner.get(response.url), "Z-reading #000001")
        self.assertEqual(self.client.get(response.url).status_code, 403)
        self.assertEqual(owner.post(url, data).status_code, 409)
        sibling.refresh_from_db()
        self.assertIsNone(sibling.z_reading_id)
        second.refresh_from_db()
        self.assertEqual(handover(second)["balance"], "80.00")
        self.assertContains(owner.get(url), "No tracked shifts")
        self.assertIsNone(saved.snapshot["rows"][-1]["retained"])
        CashierShift.objects.create(terminal=self.terminal, store=self.branch, cashier=self.staff,
                                    opening=80, received=80, previous=second)
        self.assertEqual(owner.get(url).context["data"]["count"], 0)
        self.assertEqual(owner.get(response.url).context["data"]["count"], 2)

    def test_owner_can_monitor_without_taking_lease_and_review_handover(self):
        from django.test import Client
        from apps.stores.models import POSTerminalLease
        from apps.stores.business_workspace_session import KEY
        from apps.sales.models import CashierShift, ShiftEvent, ShiftPolicy
        from django.utils import timezone

        self.open_pos()
        self.acquire()
        self.allow("shift_open")
        self.allow("shift_close")
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        previous = CashierShift.objects.create(store=self.branch, terminal=self.terminal, cashier=self.owner,
                                               opening=300, counted=300, retained=200, active=None,
                                               closed_at=timezone.now(), closed_by=self.owner, recipient="Owner")
        url = reverse("sales:cash_drawers")
        self.assertEqual(self.client.get(url).status_code, 403)
        observer = Client()
        observer.force_login(self.owner)
        observer.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        workspace = observer.session[KEY]
        lease = POSTerminalLease.objects.values().get(terminal=self.terminal)
        self.assertContains(observer.get(reverse("stores:business_workspace_home")), url)
        dashboard = observer.get(url)
        history = reverse("sales:drawer_history", args=[self.terminal.pk])
        self.assertContains(dashboard, history)
        self.assertEqual(self.client.get(history).status_code, 403)
        self.assertContains(observer.get(history), "1 closed shift")
        self.assertContains(dashboard, "Main till")
        self.assertContains(dashboard, "Second till")
        self.assertNotContains(observer.get(url, {"branch": self.branch.pk}), "Second till")
        self.assertEqual(observer.get(url, {"branch": "9999999"}).status_code, 403)
        self.assertEqual(observer.session[KEY], workspace)
        self.assertEqual(POSTerminalLease.objects.values().get(terminal=self.terminal), lease)
        state = self.post("shift", {"action": "status"}).json()["handover"]
        self.assertEqual(state["balance"], "200.00")
        opening = dict(action="shift_open", key=str(uuid4()), reference=state["reference"])
        self.assertEqual(self.post("shift", opening).status_code, 400)
        self.assertTrue(self.post("shift", dict(opening, received="190", note="Counted twice")).json()["review"])
        self.assertFalse(CashierShift.objects.filter(active=True).exists())
        event = ShiftEvent.objects.get(operation="recount")
        decision = dict(event=event.pk, revision=workspace["revision"], decision="accept", note="Verified in person")
        review = reverse("sales:drawer_review")
        self.assertContains(observer.get(url), "Counted twice")
        self.assertEqual(self.client.post(review, decision).status_code, 403)
        self.assertEqual(observer.post(review, dict(decision, revision="old")).status_code, 403)
        self.assertEqual(observer.post(review, decision).status_code, 302)
        self.assertEqual(observer.post(review, decision).status_code, 403)
        opening.update(ack=True, key=str(uuid4()))
        self.assertEqual(self.post("shift", opening).status_code, 400)
        opening["reference"] = self.post("shift", {"action": "status"}).json()["handover"]["reference"]
        current = self.post("shift", opening).json()
        shift = CashierShift.objects.get(active=True)
        self.assertEqual((shift.previous, shift.received, shift.opening), (previous, 190, 190))
        self.assertContains(observer.get(url), "Expected cash")
        close = dict(action="shift_close", key=str(uuid4()), amount="190", shift=shift.pk,
                     version=current["version"], mode="retain", portion="50", ack=True)
        self.start_count(close)
        self.assertEqual(self.post("shift", close).status_code, 403)
        self.allow("cash_out")
        self.assertEqual(self.post("shift", close).status_code, 400)
        self.assertEqual(self.post("shift", dict(close, recipient=str(self.staff.pk))).status_code, 400)
        close["recipient"] = str(self.owner.pk)
        self.assertEqual(self.post("shift", dict(close, portion="191")).status_code, 400)
        self.assertEqual(self.post("shift", dict(close, ack=False)).status_code, 400)
        state = self.post("shift", close).json()
        self.assertEqual(state["report"]["Collected at close"], "140")
        self.assertEqual(state["handover"]["balance"], "50")
        self.assertContains(observer.get(url), "Collection recipient")
        self.acquire()
        self.assertEqual(self.post("shift", dict(opening, reference=state["handover"]["reference"],
                                                key=str(uuid4()), amount="20")).status_code, 200)
        self.assertEqual(CashierShift.objects.get(active=True).opening, 70)
        from apps.sales.models import CashCollection
        collection = CashCollection.objects.get(shift=shift)
        self.assertEqual(collection.expected, 140)
        self.assertIsNone(collection.received)
        inbox = reverse("sales:cash_collections")
        self.assertContains(observer.get(reverse("stores:business_workspace_home")), "awaiting your count")
        self.assertContains(observer.get(inbox), "140.00")
        payload = dict(collection=collection.pk, revision=workspace["revision"], received="139", confirm="yes")
        self.assertEqual(observer.post(inbox, payload).status_code, 400)
        payload["note"] = "Counted twice"
        self.assertEqual(observer.post(inbox, payload).status_code, 302)
        self.assertEqual(observer.post(inbox, payload).status_code, 409)
        self.assertContains(observer.get(inbox, {"status": "difference"}), "Counted twice")
        reviews = reverse("sales:collection_reviews")
        self.assertContains(self.client.get(reverse("stores:business_workspace_home")), "awaiting your investigation")
        self.assertContains(self.client.get(reviews), "Submit for approval")
        findings = dict(collection=collection.pk, revision=self.client.session[KEY]["revision"], latest=0,
                        action="submit", recount="139", note="Verified the count", confirm="yes")
        self.assertEqual(self.client.post(reviews, findings).status_code, 302)
        self.assertContains(observer.get(reverse("stores:business_workspace_home")), "awaiting your approval")
        decision = dict(collection=collection.pk, revision=workspace["revision"], latest=collection.reviews.get().pk,
                        action="approve", note="Confirmed shortage", confirm="yes")
        self.assertEqual(observer.post(reviews, decision).status_code, 302)
        self.assertContains(observer.get(reviews, {"status": "resolved"}), "Confirmed shortage")
        self.assertEqual(CashierShift.objects.get(active=True).opening, 70)

    def test_legacy_shift_requires_physical_count(self):
        from apps.sales.models import CashierShift, ShiftPolicy
        from django.utils import timezone
        self.open_pos()
        self.acquire()
        self.allow("shift_open")
        self.allow("shift_close")
        self.allow("cash_out")
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        CashierShift.objects.create(store=self.branch, terminal=self.terminal, cashier=self.staff,
                                    opening=80, counted=80, active=None, closed_at=timezone.now())
        state = self.post("shift", {"action": "status"}).json()["handover"]
        self.assertIsNone(state["balance"])
        opening = dict(action="shift_open", key=str(uuid4()), ack=True, reference=state["reference"])
        self.assertEqual(self.post("shift", opening).status_code, 400)
        current = self.post("shift", dict(opening, received="25")).json()
        self.assertEqual(CashierShift.objects.get(active=True).opening, 25)
        close = dict(action="shift_close", key=str(uuid4()), amount="25", shift=current["shift"],
                     version=current["version"], mode="all", recipient=str(self.owner.pk), ack=True)
        self.start_count(close)
        self.assertEqual(self.post("shift", close).json()["handover"]["balance"], "0")

    def test_owner_recovery_release_restores_original_cashier_shift(self):
        from apps.sales.models import CashierShift, ShiftPolicy
        from apps.stores.business_workspace_session import KEY
        self.open_pos()
        self.allow("shift_open")
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        other = POSTerminal.objects.create(store=self.branch, code="03", name="Other till")
        shift = CashierShift.objects.create(store=self.branch, terminal=self.terminal, cashier=self.staff, opening=500)
        owner, revision, _ = self.pickup_owner()
        owner.post(self.switch, {"branch": self.branch.pk, "revision": revision})
        headers = {"HTTP_X_POS_WORKSPACE": owner.session[KEY]["revision"]}
        data = {"terminal_id": self.terminal.pk}
        acquired = owner.post(reverse("sales:api_terminal_acquire"), data, content_type="application/json", **headers)
        self.assertEqual(acquired.status_code, 200)
        # The recovery operator cannot bypass unresolved sales from before the migration.
        SuspendedSale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.staff, cart=[])
        recovery = dict(headers, HTTP_X_POS_TERMINAL=str(self.terminal.pk), HTTP_X_POS_LEASE=acquired.json()["token"])
        api = reverse("sales:api_shift")
        status = owner.post(api, {"action": "status"}, content_type="application/json", **recovery).json()
        self.assertEqual(status["pending_holds"], 1)
        close = {"action": "begin_close", "shift": shift.pk, "version": status["version"]}
        blocked = owner.post(api, close, content_type="application/json", **recovery)
        self.assertContains(blocked, "held sale", status_code=400)
        options = reverse("sales:api_terminal_options")
        cards = {t["id"]: t for t in self.client.get(options).json()["terminals"]}
        self.assertTrue(cards[self.terminal.pk]["owner_recovery"])
        self.assertTrue(cards[self.terminal.pk]["in_use"])
        self.assertTrue(cards[other.pk]["in_use"])
        self.assertEqual(self.post("terminal_acquire", {"terminal_id": other.pk}).status_code, 409)
        release = dict(data, token=acquired.json()["token"])
        result = owner.post(reverse("sales:api_terminal_release"), release, content_type="application/json", **headers)
        self.assertTrue(result.json()["ok"])
        cards = {t["id"]: t for t in self.client.get(options).json()["terminals"]}
        self.assertEqual(cards[self.terminal.pk]["state"], "Resume your shift")
        self.assertFalse(cards[self.terminal.pk]["in_use"])
        self.assertTrue(cards[other.pk]["in_use"])
        self.acquire()
        self.assertEqual(self.post("shift", {"action": "status"}).json()["shift"], shift.pk)
        self.assertEqual(CashierShift.objects.get().opening, 500)

    def test_shift_isolation_and_policy(self):
        from apps.sales.models import CashierShift, ShiftPolicy
        self.open_pos()
        self.acquire()
        self.allow("shift_close")
        self.allow("shift_read")
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        row = CashierShift.objects.create(store=self.branch, terminal=self.terminal, cashier=self.owner, opening=88)
        state = self.post("shift", {"action": "status"}).json()
        self.assertEqual(state["rights"], [])
        self.assertFalse(state["mine"])
        self.assertEqual(self.post("shift", dict(action="shift_close", key=str(uuid4()), amount="88",
                                                 shift=row.pk, version=state["version"])).status_code, 403)
        self.headers["HTTP_X_POS_TERMINAL"] = str(self.other_till.pk)
        self.assertEqual(self.post("shift", {"action": "status"}).status_code, 403)
        self.headers["HTTP_X_POS_WORKSPACE"] = "old"
        self.headers["HTTP_X_POS_TERMINAL"] = str(self.terminal.pk)
        self.assertEqual(self.post("shift", {"action": "status"}).status_code, 403)

    def test_open_requires_page_and_action_and_does_not_allow_charging(self):
        self.assertEqual(self.client.get(self.pos).status_code, 403)
        response = self.open_pos()
        self.assertContains(response, "Preview only")
        self.assertContains(self.client.get(reverse("stores:store_management")), self.pos)
        self.assertNotContains(self.client.get(reverse("sales:api_terminal_options")), "Second till")
        self.assertEqual(self.post("terminal_acquire", {"terminal_id": self.other_till.pk}).status_code, 400)
        self.acquire()
        self.assertEqual(self.post("checkout", self.data).status_code, 403)
        self.assertEqual(self.post("payment_proof_upload", {}).status_code, 403)
        self.assertEqual(self.post("hold", self.data).status_code, 403)
        self.page_access.delete()
        self.assertEqual(self.client.get(self.pos).status_code, 403)
        self.assertFalse(Sale.objects.exists())

    def invoice_range(self, scope="branch", start=100, end=101, prefix="INV-"):
        from django.utils import timezone
        from apps.stores.models import RegulatoryApproval
        from apps.sales.models import InvoiceSeries
        approval = RegulatoryApproval.objects.create(
            business_entity=self.business, scope="taxpayer", approval_type="sample_authorization",
            reference_number=str(uuid4()), document_reference="private://test",
            status="verified", is_active=True, verified_at=timezone.now(), verified_by=self.owner)
        return InvoiceSeries.objects.create(
            business_entity=self.business, store=None if scope == "taxpayer" else self.branch,
            scope=scope, terminal=self.terminal if scope == "terminal" else None,
            regulatory_approval=approval, document_type="sales_invoice", prefix=prefix,
            number_start=start, number_end=end, next_number=start, status="active",
            activated_at=timezone.now(), activated_by=self.owner)

    def test_invoice_number_format_on_receipts(self):
        from apps.sales.models import InvoiceSeries, SaleInvoice

        for sequence, prefix, suffix, expected in (
            (1, "", "", "00000001"),
            (123, "", "", "00000123"),
            (123, "POS1-", "-A2", "POS1-00000123-A2"),
            (123456789, "", "", "123456789"),
        ):
            with self.subTest(expected=expected):
                invoice = SaleInvoice(series=InvoiceSeries(prefix=prefix, suffix=suffix),
                                      sequence=sequence, number=f"{prefix}{sequence}{suffix}")
                self.assertEqual(invoice.receipt_number, expected)
                invoice.series.prefix = "CHANGED-"
                self.assertEqual(invoice.receipt_number, invoice.number)

    def test_invoice_terminal_precedence_retry_exhaustion_and_reprint(self):
        from apps.sales.models import SaleInvoice
        self.allow("checkout")
        self.open_pos()
        self.acquire()
        broader = self.invoice_range("branch")
        selected = self.invoice_range("terminal", 300, 300, "T-")
        with self.settings(ERP_INVOICE_BUSINESS_IDS={self.business.pk}):
            for duplicate in (False, True):
                response = self.post("checkout", self.data)
                self.assertEqual(response.status_code, 200, response.content[:300])
                self.assertEqual(response.json()["duplicate"], duplicate)
                self.assertEqual(response.json()["invoice_number"], "T-300")
            blocked = self.post("checkout", dict(self.data, key=str(uuid4())))
            self.assertEqual(blocked.status_code, 400)
            self.assertIn("exhausted", blocked.json()["error"])
        selected.refresh_from_db()
        broader.refresh_from_db()
        self.assertEqual((selected.status, selected.next_number, broader.next_number), ("exhausted", 301, 100))
        self.assertEqual(SaleInvoice.objects.get().sequence, 300)
        self.assertEqual(Sale.objects.count(), 1)
        self.assertContains(self.client.get(response.json()["receipt_url"]), "Invoice no. T-00000300")
        self.sales_access("transactions", "receipt_view", "reprint", "invoice_pdf", "print_history")
        sale = Sale.objects.get()
        found = self.client.get(reverse("sales:sale_list"), {"q": "T-300"})
        self.assertContains(found, sale.number)
        self.assertContains(found, "T-300")
        detail = self.client.get(reverse("sales:sale_detail", args=[sale.pk]))
        self.assertContains(detail, "Invoice T-300")
        receipt_url = reverse("sales:receipt_copy", args=[sale.pk])
        self.assertContains(detail, f'href="{receipt_url}"')
        preview = self.client.get(receipt_url)
        self.assertContains(preview, "Invoice no. T-00000300")
        data = {"workspace_revision": preview.context["revision"]}
        printed = self.client.post(reverse("sales:receipt_reprint", args=[sale.pk]), data)
        self.assertContains(printed, "Invoice no. T-00000300")
        self.assertContains(printed, "Reprint requested")
        pdf = self.client.post(reverse("sales:invoice_pdf", args=[sale.pk]), data)
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF-"))
        self.assertContains(self.client.get(receipt_url), "Invoice PDF generated")
        selected.refresh_from_db()
        self.assertEqual((SaleInvoice.objects.count(), selected.next_number), (1, 301))

    def test_invoice_failures_roll_back_checkout(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.sales.models import Payment, SaleInvoice
        from apps.core.factories import on_hand
        self.allow("checkout")
        self.open_pos()
        self.acquire()
        before = on_hand(self.variant, self.warehouse)

        def blocked():
            response = self.post("checkout", self.data)
            self.assertEqual(response.status_code, 400)
            self.assertFalse(Sale.objects.exists())
            self.assertFalse(Payment.objects.exists())
            self.assertFalse(SaleInvoice.objects.exists())
            self.assertEqual(on_hand(self.variant, self.warehouse), before)

        with self.settings(ERP_INVOICE_BUSINESS_IDS={self.business.pk}):
            blocked()
            row = self.invoice_range("taxpayer")
            approval = row.regulatory_approval
            approval.valid_until = timezone.localdate() - timedelta(days=1)
            approval.save()
            blocked()
            approval.valid_until = None
            approval.save()
            second = self.invoice_range("taxpayer", 400, 410)
            blocked()
            second.status = "closed"
            second.save()
            row.refresh_from_db()
            self.assertEqual(row.next_number, 100)
            self.assertEqual(self.post("checkout", self.data).json()["invoice_number"], "INV-100")

    def test_invoice_number_cannot_be_reused_across_ranges(self):
        from apps.sales.models import SaleInvoice
        self.allow("checkout")
        self.open_pos()
        self.acquire()
        self.invoice_range(end=100)
        with self.settings(ERP_INVOICE_BUSINESS_IDS={self.business.pk}):
            self.assertEqual(self.post("checkout", self.data).status_code, 200)
            replacement = self.invoice_range()
            response = self.post("checkout", dict(self.data, key=str(uuid4())))
            self.assertEqual(response.status_code, 400)
            self.assertIn("already been issued", response.json()["error"])
            replacement.refresh_from_db()
            self.assertEqual(replacement.next_number, 100)
            self.assertEqual(SaleInvoice.objects.count(), 1)
            self.assertEqual(Sale.objects.count(), 1)

    def test_drawer_ticket_only_for_fresh_cash_portion(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import Mock
        from apps.stores.models import Printer
        from apps.stores.drawer import profile_key
        from scripts.print_agent import Agent

        profile = Printer.objects.create(
            store=self.branch, terminal=self.terminal, name="Counter", drawer_pin=2)
        self.terminal.auto_print = False
        self.terminal.save()
        self.allow("checkout")
        self.open_pos()
        self.acquire()
        queue = Mock()
        with TemporaryDirectory() as folder:
            agent = Agent(queue, "http://localhost", profile.pk, Path(folder) / "ledger",
                          drawer_key=profile_key(profile.pk), drawer_pin=2)
            for cash in (0, 4, 10):
                payments = []
                if cash:
                    payments.append({"method": "cash", "amount": str(cash)})
                if cash < 10:
                    payments.append({"method": "debit_card", "amount": str(10 - cash), "reference": "Card"})
                payload = dict(self.data, key=str(uuid4()), payments=payments, drawer_session=agent.drawer_session)
                response = self.post("checkout", payload)
                self.assertEqual(response.status_code, 200, response.content[:200])
                sale = response.json()
                self.assertFalse(sale["printer"]["auto_print"])
                self.assertFalse(sale["printer"]["simulate_drawer"])
                self.assertEqual(bool(sale["drawer_ticket"]), bool(cash))
                if cash:
                    request = dict(profile=profile.pk, job=sale["print_job"], ticket=sale["drawer_ticket"])
                    for _ in range(2):
                        self.assertEqual(agent.process("/drawer", request), (200, "queued"))
                retry = self.post("checkout", payload).json()
                self.assertTrue(retry["duplicate"])
                self.assertIsNone(retry["drawer_ticket"])
        self.assertEqual(sum(bool(c.args) for c in queue.submit.call_args_list), 2)

    def test_bulk_to_shelf_and_order_reconciliation(self):
        from datetime import timedelta
        from decimal import Decimal
        from types import SimpleNamespace
        from django.utils import timezone
        from apps.inventory import services as stock
        from apps.inventory.models import StockLevel
        from apps.sales.weighing import issue, resolve, WeighedPackage
        v = self.variant
        unit = v.product.base_unit
        unit.allow_decimal, unit.abbreviation = True, "kg"
        unit.save()
        v.measure_mode, v.selling_price = "weight", Decimal("100.00")
        v.save()
        level = StockLevel.objects.get(warehouse=self.warehouse, variant=v)
        level.quantity = 100
        level.save()
        def make(gross, count=1, mode="shelf"):
            return issue(self.warehouse, v, self.staff, dict(gross=gross, level=str(level.pk),
                         rate="100.00", mode=mode, count=str(count)))
        def balance(physical, free):
            level.refresh_from_db()
            self.assertEqual(level.quantity, Decimal(physical))
            self.assertEqual(stock.available_for_sale(v, self.warehouse), Decimal(free))
        first = make("0.25", 40)
        half = make("0.5", 40)
        make("1", 30)
        history = WeighedPackage.objects.filter(warehouse=self.warehouse)
        self.assertEqual(history.count(), 110)
        self.assertIsNone(half.deadline)
        balance(100, 40)
        with self.assertRaises(ValueError):
            make("41")
        with self.assertRaises(stock.StockError):
            stock.allocate(v, self.warehouse, 41)
        self.allow("checkout")
        self.open_pos()
        self.acquire()
        def scan(ticket):
            return self.client.get(reverse("sales:api_lookup"), {"code": ticket.code})
        sale = dict(self.data, items=[dict(variant_id=v.pk, quantity=0.5, package=half.code)])
        result = self.post("checkout", sale)
        self.assertEqual(result.status_code, 200, result.content[:200])
        self.assertEqual(Sale.objects.get().total, Decimal("50.00"))
        balance("99.5", 40)
        self.assertEqual(self.post("checkout", sale).status_code, 200)
        def close(pack, action, **extra):
            request = SimpleNamespace(user=self.staff, POST=dict(action=action, code=pack.code, reason="Inspected", **extra))
            return resolve(request, None, self.warehouse, history)
        with self.assertRaises(ValueError):
            close(half, "unpacked")
        close(first, "unpacked")
        self.assertEqual(scan(first).status_code, 400)
        balance("99.5", "40.25")
        order = make("2.3", mode="order")
        balance("99.5", "37.95")
        history.filter(pk=order.pk).update(deadline=timezone.now()-timedelta(minutes=1))
        self.assertEqual(scan(order).status_code, 400)
        balance("99.5", "37.95")
        close(order, "returned")
        balance("99.5", "40.25")
        with self.assertRaises(ValueError):
            close(order, "returned")
        old = make("1")
        with self.assertRaises(ValueError):
            close(old, "reweighed", gross="50")
        balance("99.5", "39.25")
        new = close(old, "reweighed", gross="0.750")
        self.assertEqual(scan(old).status_code, 400)
        self.assertEqual(scan(new).status_code, 200)
        balance("99.5", "39.50")

        from unittest.mock import patch
        from django.core.exceptions import PermissionDenied
        with patch("apps.core.store_inventory.adjustment_allowed", return_value=False):
            with self.assertRaises(PermissionDenied):
                close(new, "damaged")
        balance("99.5", "39.5")
        with patch("apps.core.store_inventory.adjustment_allowed", return_value=True):
            close(new, "damaged")
        balance("98.75", "39.5")
        fixed = make("0.5")
        v.pack_pricing = "current"
        v.save()
        floating = make("0.5")
        v.selling_price = Decimal("120.00")
        v.save()
        self.assertEqual(scan(fixed).json()["price"], "100.00")
        self.assertEqual(scan(floating).json()["price"], "120.00")
        both = dict(self.data, key=str(uuid4()), payments=[dict(method="cash", amount="200")],
                    items=[dict(variant_id=v.pk, quantity=0.5, package=t.code) for t in (fixed, floating)])
        self.assertEqual(self.post("checkout", both).status_code, 200)
        self.assertEqual(Sale.objects.get(idempotency_key=both["key"]).total, Decimal("110.00"))
        balance("97.75", "38.5")

    def test_station_sells_selected_package_once(self):
        from datetime import timedelta
        from decimal import Decimal
        from django.utils import timezone
        from apps.inventory.models import Batch, StockLevel
        from apps.sales.weighing import issue
        v = self.variant
        unit = v.product.base_unit
        unit.allow_decimal, unit.abbreviation = True, "kg"
        unit.save()
        v.measure_mode, v.selling_price = "weight", Decimal("350.00")
        v.save()
        expiry = timezone.localdate() + timedelta(days=7)
        batch = Batch.objects.create(variant=v, batch_number="Counter B", expiry_date=expiry)
        early = Batch.objects.create(variant=v, batch_number="Counter A", expiry_date=expiry - timedelta(days=1))
        a, b = [StockLevel.objects.create(variant=v, warehouse=self.warehouse, batch=batch_row, quantity=50)
                for batch_row in (early, batch)]
        data = dict(gross="2.350", tare="50", level=str(b.pk), rate="350.00")
        with self.assertRaises(ValueError):
            issue(self.warehouse, v, self.staff, dict(data, tare="2350"))
        pack = issue(self.warehouse, v, self.staff, data)
        self.assertEqual(pack.amount, Decimal("805"))
        self.allow("checkout")
        self.open_pos()
        self.acquire()
        lookup = reverse("sales:api_lookup")
        self.assertEqual(self.client.get(lookup, {"code": pack.code}).json()["scale_quantity"], "2.300")
        row = dict(variant_id=v.pk, quantity=2.3, package=pack.code)
        def pay(items):
            return self.post("checkout", dict(self.data, key=str(uuid4()), items=items,
                                               payments=[dict(method="cash", amount="2000")]))
        self.assertEqual(pay([dict(row, quantity=1)]).status_code, 400)
        self.assertEqual(pay([row, row]).status_code, 400)
        b.refresh_from_db()
        self.assertEqual(b.quantity, 50)
        response = pay([row])
        self.assertEqual(response.status_code, 200, response.content[:200])
        self.assertEqual(pay([row]).status_code, 400)
        self.assertEqual(self.client.get(lookup, {"code": pack.code}).status_code, 400)
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual(a.quantity, 50)
        self.assertEqual(b.quantity, Decimal("47.700"))
        self.assertEqual(Sale.objects.get().total, Decimal("805.00"))

    def test_scale_lookup_and_fractional_checkout(self):
        from decimal import Decimal
        from apps.catalog import scales
        from apps.catalog.secure_products import VariantForm
        from apps.inventory.models import StockLevel
        from django.test import RequestFactory
        unit = self.variant.product.base_unit
        unit.allow_decimal, unit.abbreviation = True, "kg"
        unit.save()
        form = VariantForm(dict(name="Standard", sku=self.variant.sku, measure_mode="weight",
                                scale_prefix="21", scale_plu="00125", scale_value="weight",
                                selling_price="350.00", wholesale_price="0", cost_price="200"), instance=self.variant)
        self.assertTrue(form.is_valid(), form.errors)
        variant = form.save()
        stock = StockLevel.objects.get(warehouse=self.warehouse, variant=variant)
        stock.quantity = 100
        stock.save()
        self.allow("checkout")
        self.open_pos()
        self.acquire()
        lookup = reverse("sales:api_lookup")
        def scan(code):
            return self.client.get(lookup, {"code": code})
        for kg in ("1.500", "0.325", "0.001"):
            request = RequestFactory().get("/", {"kg": kg})
            response = scales.label(request, variant, "/")
            body = "2100125" + f"{int(Decimal(kg)*1000):05d}"
            code = body + scales.ean.check_digit(body)
            self.assertContains(response, code)
            self.assertContains(response, "<svg")
            self.assertEqual(scan(code).json()["scale_quantity"], kg)
            self.assertEqual(scales.lookup(code, self.other.pk, None), (None, None))
        from apps.sales.kiosk import featured
        variant.product.featured = True
        variant.product.save(update_fields=["featured"])
        self.assertFalse(featured(self.warehouse).filter(pk=variant.pk).exists())
        with self.assertRaisesRegex(ValueError, "conflicts"):
            scales.lookup("2100125015007", variant.business_key, variant)
        self.assertEqual(scan("2100125015001").status_code, 400)
        self.assertEqual(scan("2100125015007").json()["scale_quantity"], "1.500")
        self.assertEqual(scan(variant.sku).json()["measure_mode"], "weight")
        invalid = dict(self.data, items=[dict(variant_id=variant.pk, quantity="0.0009")])
        self.assertEqual(self.post("checkout", invalid).status_code, 400)
        self.assertFalse(Sale.objects.exists())
        sale = dict(self.data, items=[dict(variant_id=variant.pk, quantity=1.325)],
                    payments=[dict(method="cash", amount="500")])
        result = self.post("checkout", sale)
        self.assertEqual(result.status_code, 200, result.content[:250])
        self.assertEqual(Sale.objects.get().total, Decimal("463.75"))
        stock.refresh_from_db()
        self.assertEqual(stock.quantity, Decimal("98.675"))
        variant.scale_value = "price"
        variant.save()
        self.assertEqual(scan("210012552500" + scales.ean.check_digit("210012552500")).json()["scale_quantity"], "1.500")
        with self.assertRaises(ValueError):
            scales.decode_value(variant, 52501)
        variant.selling_price = Decimal("5")
        with self.assertRaises(ValueError):
            scales.decode_value(variant, 500)

    def test_lease_cash_checkout_retry_and_revoke(self):
        from apps.stores.models import Printer
        Printer.objects.create(store=self.branch, terminal=self.terminal, name="Counter", receipt_format="roll57")
        grant = self.allow("checkout")
        self.assertEqual(self.client.get(self.pos).status_code, 403)
        self.assertTrue(self.open_pos().context["config"]["canCheckout"])
        self.assertEqual(self.post("checkout", self.data).status_code, 403)
        self.acquire()
        payload = dict(self.data, price="1", total="1")
        for duplicate in (False, True):
            response = self.post("checkout", payload)
            self.assertEqual(response.status_code, 200, response.content[:300])
            self.assertEqual(response.json()["duplicate"], duplicate)
        sale = Sale.objects.get()
        self.assertEqual(sale.total, self.variant.selling_price)
        self.assertFalse(hasattr(sale, "kitchen_ticket"))
        self.assertEqual((sale.cashier, sale.store, sale.terminal), (self.staff, self.branch, self.terminal))
        receipt = self.client.get(response.json()["receipt_url"])
        self.assertEqual(response.json()["print_job"], sale.idempotency_key.hex)
        self.assertEqual(response.json()["printer"]["profile_id"], Printer.objects.get().pk)
        self.assertEqual(response.json()["printer"]["receipt_format"], "roll57")
        self.assertEqual(receipt.context["receipt_format"], "roll57")
        self.assertContains(receipt, 'id="new-sale"')
        self.assertContains(receipt, f'href="{self.pos}"')
        fresh = self.client.get(self.pos)
        self.assertEqual(fresh.context["config"]["initial"]["items"], [])
        options = self.client.get(reverse("sales:api_terminal_options")).json()["terminals"]
        self.assertTrue(next(t for t in options if t["id"] == self.terminal.pk)["owned_by_me"])
        grant.delete()
        self.assertEqual(self.post("checkout", dict(self.data, key=str(uuid4()))).status_code, 403)
        self.assertEqual(Sale.objects.count(), 1)

    @override_settings(ERP_POS_CREDIT_ENABLED=True, ERP_OBLIGATIONS_ENABLED=True, ERP_TREASURY_ENABLED=True)
    def test_credit_checkout_authorized_atomic_and_idempotent(self):
        from datetime import timedelta
        from decimal import Decimal
        from django.utils import timezone
        from apps.customers.models import Customer
        from apps.inventory.models import StockLevel
        from apps.obligations.models import Receivable
        from apps.sales.models import CashierShift, Payment, ShiftPolicy
        from apps.treasury.models import FundAccount, FundEntry
        from apps.obligations.services import collect
        from apps.stores.business_workspace_session import current_workspace
        from apps.sales.readings import snapshot
        from apps.sales.shifts import reading
        from apps.sales.services import SaleError, process_return
        from .action_registry import OBLIGATIONS, CUSTOMERS
        for module in (OBLIGATIONS, CUSTOMERS):
            self.plan.modules.add(*required_modules(module, deployment_catalog()))
        page_key = "obligations.receivables"
        page, _ = RegisteredPage.objects.update_or_create(key=page_key, defaults={
            "module_id": OBLIGATIONS, "label": "Receivables", "is_active": True})
        for route in BY_KEY[page_key].routes:
            PageRoute.objects.update_or_create(route_name=route, slug="", defaults={"page": page})
        customer = Customer.objects.create(business_entity=self.business, name="Credit customer")
        foreign = Customer.objects.create(business_entity=self.other, name="Foreign customer")
        self.allow("checkout")
        self.allow("select_customer")
        self.assertFalse(self.open_pos().context["config"]["canCredit"])
        self.acquire()
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        shift = CashierShift.objects.create(terminal=self.terminal, store=self.branch, cashier=self.staff, opening=100)
        self.headers["HTTP_X_POS_SHIFT"] = str(shift.pk)
        due = (timezone.localdate() + timedelta(days=7)).isoformat()
        data = dict(self.data, customer_id=customer.pk, payments=[], credit_due_on=due)
        self.assertEqual(self.post("checkout", data).status_code, 403)
        search_url = reverse("customers:api_search") + "?q=Credit"
        with override_settings(ERP_CUSTOMER_CREDIT_POLICY_ENABLED=True):
            rows = self.client.get(search_url, **self.headers).json()["results"]
            self.assertEqual([row["id"] for row in rows], [customer.pk])
            self.assertNotIn("credit_max_due", rows[0])
        self.allow("credit_sale")
        self.assertTrue(self.client.get(self.pos).context["config"]["canCredit"])
        with override_settings(ERP_POS_CREDIT_ENABLED=False):
            self.assertEqual(self.post("checkout", data).status_code, 403)
        self.plan.modules.remove(OBLIGATIONS)
        self.assertEqual(self.post("checkout", data).status_code, 403)
        self.plan.modules.add(OBLIGATIONS)
        for invalid in (dict(data, customer_id=None), dict(data, customer_id=foreign.pk),
                        dict(data, payments=self.data["payments"]), dict(data, credit_due_on="bad"),
                        dict(data, credit_due_on="2020-01-01")):
            self.assertEqual(self.post("checkout", invalid).status_code, 400)
        normal = dict(data)
        normal.pop("credit_due_on")
        self.assertEqual(self.post("checkout", normal).status_code, 400)
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(Receivable.objects.exists())
        # Opt-in customer credit policy is checked at actual checkout, not client totals.
        from apps.customers.models import CustomerCreditPolicy
        with override_settings(ERP_CUSTOMER_CREDIT_POLICY_ENABLED=True):
            rows = self.client.get(search_url, **self.headers).json()["results"]
            self.assertIsNone(rows[0]["credit_max_due"])
            rejected = self.post("checkout", data)
            self.assertEqual(rejected.status_code, 400)
            self.assertIn("Customer credit is not enabled", rejected.json()["error"])
            policy = CustomerCreditPolicy.objects.create(customer=customer, credit_enabled=True,
                credit_limit=Decimal("0.01"), payment_terms_days=15, currency_symbol=self.branch.currency_symbol,
                updated_by=self.owner)
            self.assertEqual(self.post("checkout", data).status_code, 400)
            policy.credit_limit, policy.payment_terms_days = Decimal("100000"), 1
            policy.save()
            self.assertEqual(self.post("checkout", data).status_code, 400)
            policy.payment_terms_days = 15
            policy.save()
            rows = self.client.get(search_url, **self.headers).json()["results"]
            self.assertEqual(rows[0]["credit_max_due"], (timezone.localdate() + timedelta(days=15)).isoformat())
            self.assertEqual(set(rows[0]), {"id", "name", "phone", "discount", "credit_max_due"})
            # The same key is safe after rejected attempts; no stock or debt posted.
            self.assertFalse(Sale.objects.exists())
            self.assertFalse(Receivable.objects.exists())
        for duplicate in (False, True):
            with override_settings(ERP_CUSTOMER_CREDIT_POLICY_ENABLED=True):
                response = self.post("checkout", data)
            self.assertEqual(response.status_code, 200, response.content[:300])
            self.assertEqual(response.json()["duplicate"], duplicate)
            self.assertEqual(response.json()["credit_due_on"], due)
            self.assertEqual(Decimal(response.json()["cash_received"]), 0)
            self.assertIsNone(response.json()["drawer_ticket"])
        sale = Sale.objects.get()
        debt = Receivable.objects.get()
        self.assertEqual((debt.sale, debt.store, debt.customer, debt.amount), (sale, self.branch, customer, sale.total))
        self.assertEqual(debt.due_on.isoformat(), due)
        self.assertFalse(Payment.objects.exists())
        self.assertFalse(FundEntry.objects.exists())
        self.assertEqual(sale.shift, shift)
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 2)
        self.assertEqual(self.post("checkout", normal).status_code, 400)
        self.assertContains(self.client.get(response.json()["receipt_url"]), "On account")
        with self.assertRaisesMessage(SaleError, "Credit-sale returns"):
            process_return(sale=sale, user=self.staff, items=[], reason="Return", refund_method="cash")
        account = FundAccount.objects.create(store=self.branch, kind="bank", name="Collections bank")
        scope = current_workspace(self.staff, self.client.session)
        collect(scope, self.staff, receivable=debt.pk, account=account.pk, key=uuid4(), amount=debt.amount,
                reference="Collection 001")
        self.assertEqual(account.balance, debt.amount)
        self.assertFalse(Payment.objects.exists())
        shift.active, shift.closed_at, shift.retained, shift.counted = None, timezone.now(), 0, 100
        shift.save()
        self.assertEqual(Decimal(reading(shift)["Expected cash"]), 100)
        self.assertEqual(Decimal(reading(shift)["Credit sales (unpaid at checkout)"]), sale.total)
        report = snapshot(self.business, self.terminal, [shift])
        self.assertEqual(report["discrepancies"], 0)
        self.assertEqual(Decimal(report["credit_sales"]), sale.total)
        self.assertEqual(Decimal(report["cash"]), 0)

    def test_switch_and_stale_tab_are_denied(self):
        self.allow("checkout")
        self.open_pos()
        self.acquire()
        self.client.post(self.switch, {"branch": self.sibling.pk})
        response = self.client.get(self.pos)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["active_store"], self.sibling)
        options = self.client.get(reverse("sales:api_terminal_options"))
        self.assertContains(options, "Second till")
        self.assertNotContains(options, "Main till")
        self.assertEqual(self.post("checkout", self.data).status_code, 403)
        self.client.post(self.switch, {"branch": self.branch.pk})
        self.assertEqual(self.post("checkout", self.data).status_code, 403)
        self.plan.modules.remove(POS)
        self.assertEqual(self.client.get(self.pos).status_code, 403)
        self.assertFalse(Sale.objects.exists())

    def test_preparation_does_not_grant(self):
        output = StringIO()
        call_command("prepare_store_pos", stdout=output)
        self.assertIn("1 pages, 16 actions, 0 changes. No grants assigned.", output.getvalue())
        self.assertEqual(self.client.get(self.pos).status_code, 403)

    def sales_access(self, resource_code, *codes):
        page_key = "sales." + ("payment_verification" if resource_code == "payment_proofs" else resource_code)
        page, _ = RegisteredPage.objects.update_or_create(
            key=page_key, defaults={"module_id": SALES, "label": BY_KEY[page_key].label, "is_active": True})
        for name in BY_KEY[page_key].routes:
            PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
        access = JobPositionPageAccess.objects.create(position=self.position, page=page, is_allowed=True)
        resource, _ = ModuleResource.objects.get_or_create(module_id=SALES, code=resource_code, defaults={"name": resource_code})
        grants = {}
        for contract in SALES_ACTIONS:
            if contract.resource != resource_code:
                continue
            action, _ = CapabilityAction.objects.get_or_create(
                code=contract.action, defaults={"name": contract.action})
            cap, _ = ResourceCapability.objects.update_or_create(resource=resource, action=action,
                                                                  defaults={"is_active": True})
            if action.code in codes or action.code == "view":
                grants[action.code] = JobPositionCapability.objects.create(
                    position=self.position, capability=cap)
        return access, grants

    def held_access(self, *codes):
        self.held_page, self.held_grants = self.sales_access("held", *codes)
        self.open_pos()
        self.acquire()

    def park(self):
        response = self.post("hold", dict(self.data, label="Counter 1"))
        self.assertEqual(response.status_code, 200, response.content[:300])
        self.assertEqual(response.json()["url"], self.pos)
        return SuspendedSale.objects.get(pk=response.json()["hold_id"])

    def test_recipe_measured_pack(self):
        from decimal import Decimal
        from django.http import QueryDict
        from apps.catalog import recipes
        from apps.catalog.models import Product, ProductVariant, UnitOfMeasurement, UnitConversion
        from apps.inventory.models import StockLevel
        self.allow("checkout")
        self.held_access("hold", "resume")
        drink = self.variant.product
        drink.made_to_order = True
        drink.save()
        def unit(name):
            return UnitOfMeasurement.objects.create(name=name, abbreviation=name, business_entity=self.business)
        pc, kg, grams = unit("Pack"), unit("Kilo"), unit("Gram")
        sugar = Product.objects.create(name="Sugar", category=drink.category, business_entity=self.business, base_unit=pc)
        variant = ProductVariant.objects.create(product=sugar, sku="SUGAR", cost_price=30, selling_price=45)
        level = StockLevel.objects.create(warehouse=self.warehouse, variant=variant, quantity=1)
        UnitConversion.objects.create(product=sugar, from_unit=pc, to_unit=kg, factor=1)
        UnitConversion.objects.create(product=sugar, from_unit=kg, to_unit=grams, factor=1000)
        data = QueryDict("", mutable=True)
        data.update(dict(ingredient=str(variant.pk), condition="0", amount="0.10"))
        with self.assertRaises(ValueError):
            recipes.replace(drink, data)
        data["measure"] = f"{grams.pk}:1000:1"
        with self.assertRaises(ValueError):
            recipes.replace(drink, data)
        data["amount"] = "100"
        recipes.replace(drink, data)
        self.assertEqual(drink.recipe.get().quantity, Decimal("0.1"))
        saved = recipes.editor(drink, True)["rows"][0]
        self.assertEqual(saved["measure"], data["measure"])
        self.assertEqual(Decimal(saved["quantity"]), 100)
        response = self.post("preview", dict(servings=[{"id": self.variant.pk}], items=[]))
        self.assertEqual(response.json()["servings"][0]["left"], 10)

        from django.test import Client
        guest = Client()
        url = reverse("sales:kiosk")
        pair = guest.get(url).context["pair"]

        def available(quantity=0):
            items = [dict(variant_id=self.variant.pk, quantity=quantity)] if quantity else []
            return guest.post(url + "?availability=1", dict(items=items, targets=[dict(id=self.variant.pk)]),
                              content_type="application/json")

        self.assertEqual(available().status_code, 403)
        self.assertEqual(self.post("preview", dict(kiosk="pair", code=pair)).status_code, 200)
        self.assertEqual(available().status_code, 400)
        drink.featured = True
        drink.save()
        self.assertTrue(guest.get(url).context["menu"][0]["made_to_order"])
        self.assertEqual(available().json(), {"counts": [{"left": 10, "short": False}]})
        self.assertEqual(available(10).json(), {"counts": [{"left": 0, "short": False}]})
        self.assertEqual(available(11).json(), {"counts": [{"left": 0, "short": True}]})
        from datetime import timedelta
        from django.utils import timezone
        from apps.inventory.models import StockReservation

        def reserve(quantity, key):
            return guest.post(url, dict(key=key, dining="away", items=[
                dict(variant_id=self.variant.pk, quantity=quantity)]), content_type="application/json")

        key = str(uuid4())
        order = reserve(10, key).json()
        self.assertTrue(order["reserved_until"])
        self.assertEqual(reserve(10, key).json()["reference"], order["reference"])
        self.assertEqual(available().json()["counts"][0]["left"], 0)
        self.assertEqual(reserve(1, str(uuid4())).status_code, 400)
        self.assertEqual(self.post("checkout", self.data).status_code, 400)
        ref = order["reference"]
        claim = self.post("preview", dict(kiosk="load", code=ref)).json()["claim"]
        reduction = dict(kiosk="reduce", code=ref, kiosk_claim=claim, index=0, quantity=6)
        reserved = StockReservation.objects.get(reference_type="kiosk")
        for invalid in (-1, 0, 11, True, 1.5):
            self.assertEqual(self.post("preview", dict(reduction, quantity=invalid)).status_code, 400)
        result = self.post("preview", reduction)
        self.assertEqual(result.status_code, 200, result.content[:200])
        self.assertEqual(self.post("preview", dict(reduction, quantity=5)).status_code, 400)
        self.assertEqual(self.post("preview", dict(kiosk="release", code=ref,
                                                  kiosk_claim=result.json()["claim"])).status_code, 200)
        resumed = self.post("preview", dict(kiosk="load", code=ref)).json()
        self.assertEqual(resumed["items"][0]["quantity"], 6)
        self.assertEqual(resumed["reference"], ref)
        self.assertEqual(available().json()["counts"][0]["left"], 4)
        self.assertEqual(StockReservation.objects.get(pk=reserved.pk).created_at, reserved.created_at)
        self.assertFalse(Sale.objects.exists())
        StockReservation.objects.filter(reference_type="kiosk").update(created_at=timezone.now()-timedelta(minutes=16))
        self.assertEqual(available().json()["counts"][0]["left"], 10)
        ref = reserve(1, str(uuid4())).json()["reference"]
        self.assertEqual(available().json()["counts"][0]["left"], 9)
        claim = self.post("preview", dict(kiosk="load", code=ref)).json()["claim"]
        sale = dict(self.data, dining="away", kiosk_reference=ref, kiosk_claim=claim)
        preview = self.post("preview", dict(sale, servings=[{"id": self.variant.pk}]))
        self.assertEqual(preview.json()["servings"][0]["left"], 9)
        self.assertEqual(self.post("checkout", dict(sale, payments=[])).status_code, 400)
        self.assertEqual(available().json()["counts"][0]["left"], 9)
        result = self.post("checkout", sale)
        self.assertEqual(result.status_code, 200, result.content[:240])
        level.refresh_from_db()
        self.assertEqual(level.quantity, Decimal("0.9"))
        self.assertEqual(available().json()["counts"][0]["left"], 9)
        self.assertEqual(Sale.objects.get().items.get().unit_cost, 3)

    def test_recipe_required_size_capacity(self):
        from types import SimpleNamespace
        from apps.catalog.menu import revision
        from apps.sales.recipes import capacity
        from apps.sales.services import SaleError

        product = self.variant.product
        product.made_to_order = True
        product.menu_groups = [{"name": "Size", "mode": "one", "choices": [
            {"name": "Large", "price": "5.00"}, {"name": "Regular", "price": "0.00"}]}]
        parts = [SimpleNamespace(variant_id=1, quantity=10, group="", choice=""),
                 SimpleNamespace(variant_id=2, quantity=20, group="Size", choice="Large"),
                 SimpleNamespace(variant_id=2, quantity=5, group="Size", choice="Regular")]
        names = {1: "Coffee", 2: "Milk"}
        balances = {1: 30, 2: 19}
        self.assertEqual(capacity(product, parts, None, balances, names),
                         {"left": 3, "limited_by": "Coffee", "short": False})
        large = dict(revision=revision(product.menu_groups), picks=[[0]])
        self.assertEqual(capacity(product, parts, large, balances, names),
                         {"left": 0, "limited_by": "Milk", "short": False})
        with self.assertRaises(SaleError):
            capacity(product, parts, dict(large, picks=[[]]), balances, names)

    def test_recipe_checkout_hold_and_replay(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.catalog.menu import revision
        from apps.catalog.models import Product, ProductVariant, RecipeIngredient
        from apps.inventory.models import Batch, StockLevel, StockMovement
        from apps.sales.models import IngredientUsage
        self.allow("checkout")
        self.held_access("hold", "resume")
        product = self.variant.product
        product.made_to_order = True
        product.menu_groups = [{"name": "Extras", "mode": "many",
                                "choices": [{"name": "Shot", "price": "5.00"}]}]
        product.save()
        beans = Product.objects.create(name="Beans", category=product.category, base_unit=product.base_unit,
                                       business_entity=self.business)
        ingredient = ProductVariant.objects.create(product=beans, sku="BEANS", cost_price="0.50", selling_price=1)
        RecipeIngredient.objects.create(product=product, variant=ingredient, quantity=18)
        RecipeIngredient.objects.create(product=product, variant=ingredient, quantity=9, group="Extras", choice="Shot")
        def lot(days, qty, quarantined=0):
            batch = Batch.objects.create(variant=ingredient, batch_number=str(days),
                                         expiry_date=timezone.localdate() + timedelta(days=days))
            return StockLevel.objects.create(variant=ingredient, warehouse=self.warehouse, batch=batch,
                                             quantity=qty, quarantined=quarantined)
        expired, later, first = lot(-1, 90), lot(10, 40), lot(3, 20, 5)
        line = self.data["items"][0]
        line.update(quantity=2, selection=dict(revision=revision(product.menu_groups), picks=[[0]]))
        def capacity(items, **extra):
            payload = dict(items=items, servings=[{"id": self.variant.pk},
                           {"id": self.variant.pk, "selection": line["selection"]}], **extra)
            response = self.post("preview", payload)
            self.assertEqual(response.status_code, 200, response.content[:250])
            return [entry["left"] for entry in response.json()["servings"]]
        self.assertEqual(capacity([]), [3, 2])
        self.assertEqual(capacity([dict(line, quantity=1)]), [1, 1])
        self.assertEqual(capacity([{"variant_id": ingredient.pk, "quantity": 20}]), [1, 1])
        self.assertEqual(capacity([line]), [0, 0])
        self.assertEqual(self.post("preview", {"servings": [{"id": ingredient.pk}]}).status_code, 400)
        too_many = dict(self.data, items=[dict(line, quantity=3)])
        self.assertEqual(self.post("checkout", too_many).status_code, 400)
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(StockMovement.objects.filter(variant=ingredient).exists())
        hold = self.park()
        self.assertEqual(StockReservation.objects.get(variant=ingredient).quantity, 54)
        from apps.catalog.fulfillment import on_hold
        self.assertTrue(on_hold(product))
        self.assertEqual(capacity([]), [0, 0])
        self.assertEqual(capacity([], hold_id=hold.pk), [3, 2])
        self.assertEqual(capacity([line], hold_id=hold.pk), [0, 0])
        self.assertEqual(self.post("checkout", self.data).status_code, 400)
        payload = dict(self.data, hold_id=hold.pk, hold_version=hold.updated_at.isoformat())
        for duplicate in (False, True):
            response = self.post("checkout", payload)
            self.assertEqual(response.status_code, 200, response.content[:300])
            self.assertEqual(response.json()["duplicate"], duplicate)
        self.assertFalse(StockReservation.objects.filter(variant=ingredient).exists())
        for level, expected in [(expired, 90), (first, 5), (later, 1)]:
            level.refresh_from_db()
            self.assertEqual(level.quantity, expected)
        item = Sale.objects.get().items.get()
        self.assertEqual(item.unit_cost, 13.5)
        self.assertEqual(IngredientUsage.objects.filter(item=item).count(), 2)
        self.assertEqual(sum(i.quantity * i.unit_cost for i in item.ingredients.all()), 27)
        from types import SimpleNamespace
        from apps.reports.registry import profit_and_loss
        from apps.sales.models import SaleReturn
        scope = SimpleNamespace(stores=[self.branch], business_id=self.business.pk,
                                sales=Sale.objects.all(), returns=SaleReturn.objects.all)
        ingredient.cost_price = 2
        ingredient.save()
        today = timezone.localdate()
        report = profit_and_loss(scope, today, today, {})
        self.assertEqual(dict(report.rows)["Less: cost of goods sold"], -27)

        def menu(view="menu"):
            return profit_and_loss(scope, today, today, {"breakdown": view})

        row, = menu().rows
        self.assertEqual(row[2:9], ["2", item.unit, "0", item.net_amount, 13.5, 27, item.net_amount - 27])
        part, = menu("ingredients").rows
        self.assertEqual(part[2:5], ["BEANS", "Beans", "54"])
        self.assertEqual(part[6:], [27, "Recorded"])
        from apps.sales.models import SaleReturnItem
        refund = SaleReturn.objects.create(sale=item.sale, number="R-001", created_by=self.staff,
                                          reason="Test", refund_amount=5, refund_net=5, refund_tax=0)
        SaleReturnItem.objects.create(sale_return=refund, sale_item=item, quantity=1,
                                      refund_amount=5, net_amount=5, tax_amount=0)
        self.assertEqual(menu().rows[0][4:9], ["1", item.net_amount - 5, 13.5, 27, item.net_amount - 32])
        self.assertEqual(menu("ingredients").rows, [part])
        item.ingredients.update(unit_cost=0)
        self.assertIsNone(menu().rows[0][8])
        self.assertEqual(menu("ingredients").rows[0][-1], "Check cost")
        item.ingredients.all().delete()
        self.assertEqual(menu().summary[-1][1], 1)
        self.assertEqual(menu("ingredients").rows, [])

    def test_kiosk_owner_controls_and_remote_test(self):
        from datetime import timedelta
        from django.test import Client
        from django.utils import timezone
        from apps.sales.models import KioskDevice, KioskOrder
        self.allow("checkout")
        self.held_access("hold", "resume")
        guest = Client()
        url = reverse("sales:kiosk")
        pair = guest.get(url).context["pair"]
        self.assertEqual(self.post("preview", dict(kiosk="pair", code=pair)).status_code, 200)
        device = KioskDevice.objects.get(warehouse=self.warehouse)
        owner, revision, _ = self.pickup_owner()
        manage = reverse("sales:kiosk_manage")
        self.assertEqual(self.client.get(manage).status_code, 403)
        self.assertContains(owner.get(manage), "Save &amp; test printer")
        def save(version, active=True, action="save"):
            fields = dict(name="Front counter", layout="portrait", printing="auto", reset=30,
                          modes="away", paper=58, copies=2, reprint="on")
            if active:
                fields["active"] = "on"
            payload = {f"{device.pk}-{k}": v for k, v in fields.items()}
            payload.update(device=device.pk, revision=revision, version=version, action=action)
            self.assertRedirects(owner.post(manage, payload), manage)
        save(1, action="test")
        ping = url + "?heartbeat=1"
        response = guest.post(ping).json()
        self.assertTrue(response["test"])
        self.assertEqual(response["preferences"]["paper"], 58)
        self.assertFalse(guest.post(ping).json()["test"])
        self.assertFalse(KioskOrder.objects.exists())
        data = dict(key=str(uuid4()), dining="here", items=self.data["items"])
        response = guest.post(url, data, content_type="application/json")
        self.assertContains(response, "order type", status_code=400)
        save(2, active=False)
        self.assertEqual(guest.post(ping).status_code, 403)
        self.assertContains(guest.get(url), "Ordering paused")
        save(3)
        KioskDevice.objects.filter(pk=device.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        pair = guest.get(url).context["pair"]
        self.assertEqual(self.post("preview", dict(kiosk="pair", code=pair)).status_code, 200)
        self.assertEqual(guest.get(url).context["preferences"]["name"], "Front counter")

    def test_five_kiosks_share_three_tills(self):
        from django.test import Client
        from apps.sales.kiosk import handle_claim
        from apps.sales.services import SaleError

        self.allow("checkout")
        self.held_access("hold", "resume")
        product = self.variant.product
        product.featured = product.made_to_order = True
        product.save()
        url = reverse("sales:kiosk")
        references = []
        for _ in range(5):
            guest = Client()
            pair = guest.get(url).context["pair"]
            self.assertEqual(self.post("preview", dict(kiosk="pair", code=pair)).status_code, 200)
            data = dict(key=str(uuid4()), dining="here", items=self.data["items"])
            order = guest.post(url, data, content_type="application/json")
            references.append(order.json()["reference"])
        self.assertEqual(len(set(references)), 5)
        tills = [self.terminal] + [POSTerminal.objects.create(
            store=self.branch, code=code, name="Till " + code) for code in ("03", "04")]
        for i, terminal in enumerate(tills):
            handle_claim({"kiosk": "load"}, references[i], self.warehouse, terminal, uuid4())
        rows = self.post("preview", {"kiosk": "queue"}).json()["orders"]
        self.assertEqual([row["terminal"] for row in rows], ["01", "03", "04", None, None])
        with self.assertRaises(SaleError):
            handle_claim({"kiosk": "load"}, references[0], self.warehouse, tills[2], uuid4())
        with self.assertRaises(SaleError):
            handle_claim({"kiosk": "load"}, references[-1], self.sibling_warehouse, self.other_till, uuid4())

    def test_cancel_claimed_kiosk_order(self):
        from django.test import Client
        from apps.sales.models import KioskOrder, KitchenTicket
        from apps.audit_logs.models import AuditLog

        self.allow("checkout")
        self.held_access("hold", "resume", "discard")
        product = self.variant.product
        product.featured = product.made_to_order = True
        product.save()
        guest = Client()
        url = reverse("sales:kiosk")
        self.post("preview", dict(kiosk="pair", code=guest.get(url).context["pair"]))
        data = dict(key=str(uuid4()), dining="here", items=self.data["items"])
        ref = guest.post(url, data, content_type="application/json").json()["reference"]
        order = KioskOrder.objects.get(reference=ref)
        for key in [str(order.pk), "unrelated"]:
            StockReservation.objects.create(warehouse=self.warehouse, variant=self.variant, quantity=1,
                                            reference_type="kiosk", reference_id=key)
        token = self.post("preview", dict(kiosk="load", code=ref)).json()["claim"]
        cancel = dict(kiosk="cancel", code=ref, kiosk_claim=token, reason="Customer changed plans")
        self.assertEqual(self.post("preview", dict(cancel, reason=" ")).status_code, 400)
        self.assertEqual(self.post("preview", dict(cancel, kiosk_claim="wrong")).status_code, 400)
        self.assertEqual(self.post("preview", dict(kiosk="release", code=ref, kiosk_claim=token)).status_code, 200)
        self.assertEqual(self.post("preview", cancel).status_code, 400)
        self.assertEqual(StockReservation.objects.count(), 2)
        cancel["kiosk_claim"] = self.post("preview", dict(kiosk="load", code=ref)).json()["claim"]
        self.assertEqual(self.post("preview", cancel).json()["cancelled"], ref)
        order.refresh_from_db()
        self.assertEqual(order.cancelled_by, self.staff)
        self.assertEqual(order.cancellation_reason, cancel["reason"])
        self.assertIsNotNone(order.cancelled_at)
        self.assertIsNone(order.claim_token)
        self.assertTrue(AuditLog.objects.filter(user=self.staff, message__contains=ref).exists())
        self.assertEqual(StockReservation.objects.get().reference_id, "unrelated")
        self.assertEqual(self.post("preview", dict(kiosk="queue")).json()["orders"], [])
        self.assertEqual(self.post("preview", dict(kiosk="load", code=ref)).status_code, 400)
        self.assertEqual(guest.post(url, data, content_type="application/json").status_code, 400)
        self.assertEqual(self.post("checkout", dict(self.data, kiosk_reference=ref, dining="here",
                                                    kiosk_claim=cancel["kiosk_claim"])).status_code, 400)
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(KitchenTicket.objects.exists())

    def test_kiosk_remove_park_resume_and_pay(self):
        from django.test import Client
        from apps.catalog.models import ProductVariant
        from apps.sales.models import KioskOrder

        self.allow("checkout")
        self.held_access("hold", "resume")
        product = self.variant.product
        product.featured = product.made_to_order = True
        product.save()
        extra = ProductVariant.objects.create(product=product, sku="EXTRA", name="Large", selling_price=40)
        guest = Client()
        url = reverse("sales:kiosk")
        code = guest.get(url).context["pair"]
        self.post("preview", dict(kiosk="pair", code=code))
        data = dict(key=str(uuid4()), dining="here",
                    items=[dict(variant_id=extra.pk, quantity=2), *self.data["items"]])
        ref = guest.post(url, data, content_type="application/json").json()["reference"]
        token = self.post("preview", dict(kiosk="load", code=ref)).json()["claim"]
        denied = dict(kiosk="cancel", code=ref, kiosk_claim=token, reason="Duplicate")
        self.assertEqual(self.post("preview", denied).status_code, 403)
        change = dict(kiosk="reduce", code=ref, index=0, quantity=0, kiosk_claim=token)
        self.assertEqual(self.post("preview", dict(change, kiosk_claim="wrong")).status_code, 400)
        updated = self.post("preview", change).json()
        order = KioskOrder.objects.get(reference=ref)
        self.assertEqual(order.items, self.data["items"])
        self.assertEqual(len(order.slip["lines"]), 1)
        self.assertEqual(self.post("preview", dict(kiosk="release", code=ref,
                                                  kiosk_claim=updated["claim"])).status_code, 200)
        self.assertFalse(SuspendedSale.objects.exists())
        self.assertFalse(Sale.objects.exists())
        resumed = self.post("preview", dict(kiosk="load", code=ref)).json()
        self.assertEqual([r["id"] for r in resumed["items"]], [self.variant.pk])
        sale = dict(self.data, dining="here", kiosk_reference=ref, kiosk_claim=resumed["claim"])
        self.assertEqual(self.post("checkout", sale).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.sale.items.get().variant_id, self.variant.pk)
        self.assertEqual(order.sale.total, self.variant.selling_price)

    def test_kiosk_pair_submit_retrieve_pay_once(self):
        from django.test import Client
        from apps.sales.models import KitchenTicket, KioskOrder
        self.allow("checkout")
        self.held_access("hold", "resume")
        url = reverse("sales:kiosk")
        guest = Client()
        data = dict(key=str(uuid4()), dining="away", items=self.data["items"])
        pair = guest.get(url).context["pair"]
        submit = lambda: guest.post(url, data, content_type="application/json")
        self.assertEqual(submit().status_code, 403)
        self.assertEqual(self.post("preview", dict(kiosk="pair", code=pair)).status_code, 200)
        self.assertEqual(self.post("preview", dict(kiosk="pair", code=pair)).status_code, 400)
        product = self.variant.product
        product.featured = False
        product.made_to_order = True
        product.save()
        self.assertEqual(submit().status_code, 400)
        product.featured = True
        product.save()
        self.assertContains(guest.get(url), product.name)
        result = submit().json()
        ref = result["reference"]
        self.assertEqual(result["slip"]["lines"][0]["qty"], 1)
        self.assertEqual(result["slip"], submit().json()["slip"])
        self.assertEqual(result["preferences"]["printing"], "display")
        self.assertRegex(ref, r"^[0-9]{8}$")
        self.assertEqual(submit().json()["reference"], ref)
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(KitchenTicket.objects.exists())
        from datetime import timedelta
        from django.utils import timezone
        from apps.sales.kiosk import handle_claim, open_orders
        from apps.sales.services import SaleError
        self.assertTrue(result["qr"].startswith("M"))
        self.assertFalse(open_orders(self.sibling_warehouse).exists())
        second = POSTerminal.objects.create(store=self.branch, code="03", name="Other till")
        lease = uuid4()
        def other(action, claim=None):
            return handle_claim(dict(kiosk=action, kiosk_claim=claim), ref, self.warehouse, second, lease)

        def queue():
            return self.post("preview", {"kiosk": "queue"}).json()["orders"]

        self.assertEqual(queue()[0]["reference"], ref)
        self.assertIsNone(queue()[0]["terminal"])
        other("load")
        self.assertEqual(queue()[0]["terminal"], second.code)
        self.assertEqual(self.post("preview", dict(kiosk="load", code=ref)).status_code, 400)
        self.assertEqual(self.post("checkout", dict(self.data, dining="away", kiosk_reference=ref)).status_code, 400)
        KioskOrder.objects.update(claim_until=timezone.now()-timedelta(seconds=1))
        load = self.post("preview", dict(kiosk="load", code=ref)).json()
        self.assertEqual(load["dining"], "away")
        token = load["claim"]
        with self.assertRaises(SaleError):
            other("load")
        with self.assertRaises(SaleError):
            other("release", token)
        for action in ("renew", "release"):
            response = self.post("preview", dict(kiosk=action, code=ref, kiosk_claim=token))
            self.assertEqual(response.status_code, 200)
        self.assertIsNone(queue()[0]["terminal"])
        claim = self.post("preview", dict(kiosk="load", code=ref)).json()["claim"]
        sale = dict(self.data, dining="away", kiosk_reference=ref, kiosk_claim=claim)
        self.assertEqual(self.post("checkout", dict(sale, kiosk_claim=token)).status_code, 400)
        self.assertEqual(self.post("checkout", dict(sale, dining="here")).status_code, 400)
        self.assertEqual(self.post("checkout", dict(sale, payments=[])).status_code, 400)
        self.assertIsNone(KioskOrder.objects.get().sale_id)
        self.assertEqual(self.post("checkout", sale).status_code, 200)
        self.assertTrue(self.post("checkout", sale).json()["duplicate"])
        self.assertEqual(self.post("checkout", dict(sale, key=str(uuid4()))).status_code, 400)
        self.assertEqual(KitchenTicket.objects.get().sale.dining, "away")
        self.assertEqual(KioskOrder.objects.get().sale, Sale.objects.get())
        self.assertEqual(queue(), [])

    def test_kitchen_paid_order(self):
        from apps.sales.models import KitchenTicket
        self.allow("checkout")
        self.held_access("hold", "resume")
        product = self.variant.product
        product.made_to_order = True
        product.save()
        hold = self.park()
        self.assertFalse(KitchenTicket.objects.exists())
        payload = dict(self.data, hold_id=hold.pk, hold_version=hold.updated_at.isoformat())
        self.assertEqual(self.post("checkout", dict(payload, payments=[])).status_code, 400)
        self.assertFalse(KitchenTicket.objects.exists())
        response = self.post("checkout", payload)
        self.assertEqual(response.status_code, 200, response.content[:150])
        ticket = KitchenTicket.objects.get()
        self.assertEqual(response.json()["pickup_number"], ticket.number)
        self.assertContains(self.client.get(response.json()["receipt_url"]), "Pickup " + ticket.number)
        self.assertEqual(self.post("checkout", payload).json()["pickup_number"], ticket.number)
        self.assertEqual(KitchenTicket.objects.count(), 1)
        queue = reverse("sales:kitchen")
        self.assertEqual(self.client.get(queue).status_code, 403)
        _, grants = self.sales_access("kitchen", "prepare", "claim")
        self.assertContains(self.client.get(queue), 'id="tickets"')
        self.assertContains(self.client.get(queue + "?display=1"), "Ready for pickup")
        feed = queue + "?feed=1"
        response = self.client.get(feed)
        self.assertEqual(response.status_code, 200, response.content[:150])
        order = response.json()["orders"][0]
        self.assertEqual(order["status"], "waiting")
        self.assertTrue(response.json()["prepare"] and response.json()["claim"])
        self.assertEqual(self.client.get(feed + "&display=1").json()["orders"],
                         [{"number": ticket.number, "status": "waiting"}])
        claim = reverse("sales:kitchen_claim", args=[ticket.pk])
        prepare = reverse("sales:kitchen_prepare", args=[ticket.pk])
        from apps.stores.business_workspace_session import current_workspace
        revision = current_workspace(self.staff, self.client.session).revision
        alerts = reverse("core:notifications")
        query = {"actions": 1, "revision": revision}
        self.assertContains(self.client.get(alerts, query), "Prepare orders")
        data = dict(version=1, revision=revision)
        self.assertEqual(self.client.post(claim, data).status_code, 409)
        data.update(line=order["lines"][0]["id"], done=1)
        self.assertEqual(self.client.post(prepare, dict(data, revision="stale")).status_code, 403)
        self.assertEqual(self.client.post(prepare, data).status_code, 200)
        self.assertEqual(self.client.post(prepare, data).status_code, 409)
        self.assertEqual(self.client.get(feed).json()["orders"][0]["status"], "ready")
        self.assertContains(self.client.get(alerts, query), "Hand over ready orders")
        self.assertEqual(self.client.post(prepare, dict(data, version=2, done=0)).status_code, 200)
        self.assertEqual(self.client.post(claim, dict(data, version=3)).status_code, 409)
        self.assertEqual(self.client.post(prepare, dict(data, version=3)).status_code, 200)
        self.assertEqual(self.client.post(claim, dict(data, version=4)).status_code, 200)
        self.assertEqual(self.client.post(claim, dict(data, version=4)).status_code, 404)
        self.assertEqual(self.client.get(feed).json()["orders"], [])
        self.assertNotContains(self.client.get(alerts, query), "Hand over ready orders")
        ticket.refresh_from_db()
        self.assertEqual(ticket.claimed_by, self.staff)

    def test_touch_menu_category_union_and_featured_search(self):
        from apps.catalog.models import Category, Product, ProductVariant
        self.open_pos()
        source = self.variant.product
        ids = []
        for i in range(3):
            category = Category.objects.create(name=f"Menu {i}", code=f"MC{i}", business_entity=self.business)
            ids.append(category.pk)
            product = Product.objects.create(name=f"Cafe {i}", business_entity=self.business,
                                             category=category, base_unit=source.base_unit,
                                             made_to_order=True, featured=True)
            for j in range(7):
                ProductVariant.objects.create(product=product, sku=f"MC{i}-{j}", name=f"Drink {j}", selling_price=10)
        url = reverse("sales:api_search")
        params = dict(menu=1, category=f"{ids[0]},{ids[1]}", q="CAFE")
        page = self.client.get(url, params).json()
        self.assertEqual(len(page["results"]), 12)
        self.assertEqual(len(page["categories"]), 3)
        self.assertEqual(page["categories"][0][2], 7)
        self.assertEqual(len(self.client.get(url, dict(params, page=2)).json()["results"]), 2)
        self.assertEqual(len(self.client.get(url, dict(params, q="mc1-3")).json()["results"]), 1)
        self.assertFalse(self.client.get(url, dict(params, q="MC2")).json()["results"])
        self.assertFalse(self.client.get(url, dict(params, category="invalid")).json()["results"])

    def test_touch_menu_choices(self):
        from decimal import Decimal
        self.allow("checkout")
        self.held_access("hold", "resume")
        product = self.variant.product
        product.made_to_order = product.featured = True
        product.menu_groups = [
            {"name": "Size", "mode": "one", "choices": [
                {"name": "Small", "price": "0.00"}, {"name": "Large", "price": "5.00"}]},
            {"name": "Extras", "mode": "many", "choices": [{"name": "Shot", "price": "2.50"}]},
        ]
        product.save()
        from apps.catalog.models import ProductVariant
        duplicate = ProductVariant.objects.create(product=product, name="Large", sku="DUPLICATE-LARGE", selling_price=10)
        menu = self.client.get(reverse("sales:api_search"), {"menu": "1"}).json()
        self.assertEqual([row["id"] for row in menu["results"]], [self.variant.pk])
        self.assertFalse(duplicate.is_default)
        revision = menu["results"][0]["menu_revision"]
        line = self.data["items"][0]
        for picks in ([[], []], [[0, 1], []], [[0], [0, 0]], [[-1], []]):
            bad = dict(line, selection=dict(revision=revision, picks=picks))
            self.assertEqual(self.post("preview", dict(self.data, items=[bad])).status_code, 400)
        self.assertEqual(self.post("checkout", self.data).status_code, 400)
        small = dict(line, selection=dict(revision=revision, picks=[[0], []]))
        large = dict(line, selection=dict(revision=revision, picks=[[1], [0]], note="Less ice", price=0))
        self.data["items"] = [small, large, small]
        response = self.post("preview", self.data)
        self.assertEqual(response.status_code, 200, response.content[:300])
        response_preview = response.json()
        items = response_preview["items"]
        self.assertEqual(len(items), 2)
        self.assertEqual(Decimal(items[0]["quantity"]), 2)
        self.assertEqual(Decimal(items[1]["unit_price"]), self.variant.selling_price + Decimal("7.50"))
        hold = self.park()
        self.assertEqual(len(hold.cart), 2)
        initial = self.client.get(self.pos + "?hold=" + str(hold.pk)).context["config"]["initial"]
        self.assertEqual(initial["items"][1]["selection"]["note"], "Less ice")
        payload = dict(self.data, hold_id=hold.pk, hold_version=hold.updated_at.isoformat())
        payload["payments"] = [{"method": "cash", "amount": "1000.00"}]
        response = self.post("checkout", payload)
        self.assertEqual(response.status_code, 200, response.content[:300])
        sale = Sale.objects.get()
        self.assertEqual(sale.items.count(), 2)
        item = sale.items.get(customization__contains="Large")
        self.assertEqual(item.unit_price, self.variant.selling_price + Decimal("7.50"))
        self.assertIn("Shot · Note: Less ice", item.customization)
        self.sales_access("kitchen", "prepare")
        feed = reverse("sales:kitchen") + "?feed=1"
        queue = self.client.get(feed).json()
        self.assertFalse(queue["claim"])
        self.assertEqual(len(queue["orders"]), 1)
        order = queue["orders"][0]
        self.assertEqual(order["lines"][0]["quantity"], "2")
        self.assertEqual(order["lines"][1]["options"], item.customization)
        prepare = reverse("sales:kitchen_prepare", args=[order["id"]])
        claim = reverse("sales:kitchen_claim", args=[order["id"]])
        data = dict(revision=self.headers["HTTP_X_POS_WORKSPACE"], version=1, line=item.pk, done=1)
        self.assertEqual(self.client.post(prepare, data).status_code, 200)
        self.assertEqual(self.client.get(feed).json()["orders"][0]["status"], "preparing")
        self.assertEqual(self.client.post(claim, dict(data, version=2)).status_code, 403)
        item.returned_quantity = item.quantity
        item.save(update_fields=["returned_quantity"])
        self.assertEqual(self.client.get(feed).json()["orders"][0]["status"], "waiting")
        item.returned_quantity = 0
        item.save(update_fields=["returned_quantity"])
        self.assertEqual(sale.total, Decimal(response_preview["totals"]["total"]))
        product.menu_groups[1]["choices"][0]["price"] = "5.00"
        product.save()
        self.assertEqual(self.post("preview", self.data).status_code, 400)
        receipt = self.client.get(response.json()["receipt_url"])
        self.assertContains(receipt, "Shot · Note: Less ice")

    def test_touch_menu_held_and_checkout_without_inventory(self):
        from apps.inventory.models import StockLevel, StockMovement
        self.allow("checkout")
        self.held_access("hold", "resume")
        product = self.variant.product
        product.made_to_order = product.featured = True
        product.save()
        StockLevel.objects.filter(variant=self.variant).delete()
        menu = self.client.get(reverse("sales:api_search"), {"menu": "1"}).json()
        self.assertEqual(menu["results"][0]["id"], self.variant.pk)
        search = self.client.get(reverse("sales:api_search"), {"q": self.variant.sku})
        self.assertEqual(search.json()["results"][0]["id"], self.variant.pk)
        self.assertIsNone(menu["results"][0]["available"])
        hold = self.park()
        self.assertFalse(StockReservation.objects.filter(variant=self.variant).exists())
        payload = dict(self.data, hold_id=hold.pk, hold_version=hold.updated_at.isoformat())
        response = self.post("checkout", payload)
        self.assertEqual(response.status_code, 200, response.content[:320])
        self.assertTrue(Sale.objects.exists())
        self.assertFalse(StockMovement.objects.filter(variant=self.variant).exists())
        from apps.sales.models import SaleItem
        self.assertEqual(SaleItem.objects.get(variant=self.variant).quantity, 1)

    def test_touch_shift_requires_clearing_holds(self):
        from apps.sales.models import ShiftPolicy
        self.held_access("hold", "resume", "discard")
        self.allow("shift_open")
        self.allow("shift_close")
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        state = self.post("shift", dict(action="shift_open", ack=True, reference="first",
                                         amount="0", key=str(uuid4()))).json()
        self.headers["HTTP_X_POS_SHIFT"] = str(state["shift"])
        hold = self.park()
        self.assertEqual(hold.shift_id, state["shift"])
        row = self.client.get(self.pos, {"panel": "holds"}).json()["rows"][0]
        close = dict(action="begin_close", shift=state["shift"], version=state["version"])
        self.assertIn("held sale", self.post("shift", close).json()["error"])
        response = self.client.post(row["discard"], {"hold_version": row["version"],
            "workspace_revision": self.headers["HTTP_X_POS_WORKSPACE"]}, HTTP_ACCEPT="application/json")
        self.assertTrue(response.json()["ok"])
        self.assertEqual(self.post("shift", close).status_code, 200)
        self.assertEqual(self.post("hold", self.data).status_code, 409)

    def test_hold_resume_update_and_checkout(self):
        self.allow("checkout")
        self.held_access("hold", "resume")
        hold = self.park()
        reserved = StockReservation.objects.filter(reference_type="hold", reference_id=str(hold.pk))
        self.assertEqual(reserved.get().quantity, 1)
        self.assertFalse(Sale.objects.exists())
        url = reverse("sales:hold_resume", args=[hold.pk])
        response = self.client.get(reverse("sales:hold_list"))
        self.assertContains(response, url)
        self.assertNotContains(response, reverse("sales:hold_discard", args=[hold.pk]))
        resumed = self.client.get(url, follow=True)
        self.assertEqual(resumed.status_code, 200)
        initial = resumed.context["config"]["initial"]
        self.assertEqual(initial["hold_id"], hold.pk)
        self.assertEqual(initial["items"][0]["id"], self.variant.pk)
        cart = dict(self.data, hold_id=hold.pk, hold_version=initial["hold_version"],
                    items=[{"variant_id": self.variant.pk, "quantity": 2}])
        self.assertEqual(self.post("hold", cart).status_code, 200)
        self.assertEqual(SuspendedSale.objects.count(), 1)
        self.assertEqual(reserved.get().quantity, 2)
        self.assertEqual(self.post("checkout", cart).status_code, 400)
        self.assertEqual(self.post("hold", cart).status_code, 400)
        hold.refresh_from_db()
        cart["hold_version"] = hold.updated_at.isoformat()
        self.assertEqual(self.post("checkout", cart).status_code, 200)
        self.assertFalse(reserved.exists())
        self.assertFalse(SuspendedSale.objects.exists())
        self.assertTrue(self.post("checkout", cart).json()["duplicate"])
        self.assertEqual(Sale.objects.count(), 1)

    def test_discard_requires_current_version_and_own_cart(self):
        self.held_access("hold", "discard", "view_branch")
        hold = self.park()
        peer = SuspendedSale.objects.create(store=self.branch, warehouse=self.warehouse,
                                             cashier=self.owner, label="Another till")
        url = reverse("sales:hold_discard", args=[hold.pk])
        other = reverse("sales:hold_discard", args=[peer.pk])
        response = self.client.get(reverse("sales:hold_list"))
        self.assertContains(response, "Another till")
        self.assertNotContains(response, other)
        self.assertContains(response, url)
        self.assertContains(response, hold.updated_at.isoformat())
        data = dict(workspace_revision=self.headers["HTTP_X_POS_WORKSPACE"],
                    hold_version=hold.updated_at.isoformat())
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(other, data).status_code, 404)
        self.assertEqual(self.client.post(url, dict(data, workspace_revision="old")).status_code, 403)
        self.assertEqual(self.client.post(url, dict(data, hold_version="old")).status_code, 302)
        self.assertEqual(self.client.get(self.pos, {"hold": hold.pk}).status_code, 403)
        self.assertTrue(StockReservation.objects.filter(reference_id=str(hold.pk)).exists())
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertFalse(StockReservation.objects.filter(reference_id=str(hold.pk)).exists())
        self.assertEqual(SuspendedSale.objects.get(), peer)
        self.assertFalse(Sale.objects.exists())

    def test_resume_grant_and_held_page_rechecked(self):
        self.allow("checkout")
        self.held_access("hold", "resume", "view_branch")
        hold = self.park()
        peer = SuspendedSale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.owner)
        self.assertEqual(self.client.get(self.pos, {"hold": peer.pk}).status_code, 404)
        self.held_grants["resume"].delete()
        self.assertEqual(self.client.get(reverse("sales:hold_resume", args=[hold.pk])).status_code, 403)
        cart = dict(self.data, hold_id=hold.pk, hold_version=hold.updated_at.isoformat())
        self.assertEqual(self.post("checkout", cart).status_code, 400)
        self.assertEqual(self.post("hold", cart).status_code, 400)
        self.held_page.delete()
        self.assertEqual(self.post("hold", self.data).status_code, 403)
        self.assertFalse(Sale.objects.exists())

    def test_pricing_options_and_revocation(self):
        self.allow("checkout")
        self.held_access("hold", "resume")
        self.variant.wholesale_price = 8
        self.variant.save(update_fields=["wholesale_price"])
        cart = dict(self.data, price_type="wholesale", discount_type="percent", discount_value="10")
        for endpoint in ("preview", "hold", "checkout"):
            for extra in ({"price_type": "wholesale"}, {"customer_id": 1},
                          {"discount_type": "percent", "discount_value": "10"}):
                self.assertEqual(self.post(endpoint, dict(self.data, **extra)).status_code, 403)
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(SuspendedSale.objects.exists())
        lookup = reverse("sales:api_lookup")
        self.assertEqual(self.client.get(lookup, {"code": self.variant.sku}).json()["wholesale"], "0")
        grant = self.allow("wholesale")
        self.assertEqual(self.client.get(lookup, {"code": self.variant.sku}).json()["wholesale"], "8.00")
        self.assertEqual(self.post("preview", cart).status_code, 403)
        self.allow("discount")
        for bad in ("NaN", "-1", "101", "1.001"):
            self.assertEqual(self.post("preview", dict(cart, discount_value=bad)).status_code, 400)
        preview = self.post("preview", cart).json()["items"][0]
        self.assertEqual((preview["unit_price"], preview["discount"]), ("8.00", "0.80"))
        self.assertEqual(self.post("hold", cart).status_code, 200)
        held = SuspendedSale.objects.get()
        url = self.pos + "?hold=" + str(held.pk)
        self.assertEqual(self.client.get(url).status_code, 200)
        grant.delete()
        self.assertEqual(self.client.get(url).status_code, 404)
        changed = dict(self.data, hold_id=held.pk, hold_version=held.updated_at.isoformat())
        self.assertEqual(self.post("checkout", changed).status_code, 400)
        self.assertFalse(Sale.objects.exists())

    def test_customer_search_and_standing_discount(self):
        from apps.customers.models import Customer
        self.plan.modules.add(*required_modules("aes.retail.customers", deployment_catalog()))
        customer = Customer.objects.create(business_entity=self.business, name="Taylor", phone="09123456789",
                                           discount_percent=10)
        foreign = Customer.objects.create(business_entity=self.other, name="Taylor elsewhere")
        Customer.objects.create(business_entity=self.business, name="Taylor inactive", is_active=False)
        self.allow("checkout")
        self.assertFalse(self.open_pos().context["config"]["canCustomer"])
        url = reverse("customers:api_search") + "?q=Taylor"
        self.assertEqual(self.client.get(url, **self.headers).status_code, 403)
        grant = self.allow("select_customer")
        self.assertEqual(self.client.get(url).status_code, 403)
        rows = self.client.get(url, **self.headers).json()["results"]
        self.assertEqual([row["id"] for row in rows], [customer.pk])
        self.assertNotIn(customer.phone, rows[0]["phone"])
        self.acquire()
        self.assertEqual(self.post("checkout", dict(self.data, customer_id=foreign.pk)).status_code, 400)
        cart = dict(self.data, customer_id=customer.pk)
        self.assertEqual(self.post("preview", cart).json()["items"][0]["discount_type"], "customer")
        manual = dict(cart, discount_type="amount", discount_value="0.50")
        self.assertEqual(self.post("preview", manual).status_code, 403)
        self.allow("discount")
        self.assertEqual(self.post("preview", manual).json()["totals"]["discount_total"], "1.00")
        response = self.post("checkout", cart)
        self.assertEqual(response.status_code, 200, response.content[:300])
        sale = Sale.objects.get()
        self.assertEqual((sale.customer, sale.customer_discount_total, sale.manual_discount_total), (customer, 1, 0))
        receipt = response.json()["receipt_url"]
        self.assertEqual(self.client.get(receipt).status_code, 200)
        grant.delete()
        self.assertEqual(self.client.get(receipt).status_code, 404)
        self.assertEqual(self.post("preview", cart).status_code, 403)

    def test_store_cycle_receiving_to_verified_sale_and_partial_return(self):
        """Connect purchasing services and transfer ledger to actual workspace requests."""
        from datetime import date
        from decimal import Decimal
        from io import BytesIO
        from unittest.mock import patch
        from django.core.files.storage import InMemoryStorage
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        from apps.inventory.models import StockLevel, StockMovement
        from apps.inventory.services import transfer_stock
        from apps.purchases import services as buying
        from apps.purchases.selectors import supplier_balance
        from apps.sales.models import PaymentProof, ReturnRequest
        from apps.suppliers.models import Supplier

        levels = StockLevel.objects.filter(variant=self.variant)
        levels.update(quantity=0)
        supplier = Supplier.objects.create(business_entity=self.business, name="Cycle supplier")
        line = {"variant": self.variant, "quantity": 12, "unit_cost": 5}
        order = buying.save_order(user=self.staff, supplier=supplier, warehouse=self.warehouse,
                                  order_date=date.today(), expected_date=None, discount_amount=0,
                                  tax_rate=0, notes="", lines=[line])
        buying.submit(order, self.staff)
        buying.approve(order, self.owner)
        buying.receive(order, self.staff, [{"item": order.items.get(), "quantity": 10}])
        self.assertEqual(order.items.get().remaining_quantity, 2)
        buying.create_return(supplier=supplier, warehouse=self.warehouse, lines=[dict(line, quantity=1)],
                             reason="Damaged package", user=self.staff, purchase_order=order)
        self.assertEqual(supplier_balance(supplier), 45)
        buying.record_payment(supplier=supplier, user=self.owner, amount=45, method="cash", purchase_order=order)
        self.assertEqual(supplier_balance(supplier), 0)
        self.assertEqual(order.balance_due, 0)
        transfer_stock(from_warehouse=self.warehouse, to_warehouse=self.sibling_warehouse,
                       lines=[(self.variant, 2)], user=self.staff)
        self.assertEqual(levels.get(warehouse=self.warehouse).quantity, 7)
        self.assertEqual(levels.get(warehouse=self.sibling_warehouse).quantity, 2)

        storage = patch.object(PaymentProof._meta.get_field("image"), "storage", InMemoryStorage())
        storage.start()
        self.addCleanup(storage.stop)
        self.allow("checkout")
        self.sales_access("transactions")
        self.sales_access("returns", "request", "approve")
        self.sales_access("payment_proofs", "view_branch", "view_image", "approve")
        self.held_access("hold", "resume")
        self.data["items"][0]["quantity"] = 2
        held = self.park()
        self.assertEqual(levels.get(warehouse=self.warehouse).quantity, 7)
        total = self.post("preview", self.data).json()["totals"]["total"]
        payment = dict(method="gcash", amount=total, payment_key=str(uuid4()), reference="CYCLE-001")
        photo = BytesIO()
        Image.new("RGB", (3, 3), "blue").save(photo, "PNG")
        upload = self.client.post(reverse("sales:api_payment_proof_upload"), dict(
            payment, checkout_key=self.data["key"],
            image=SimpleUploadedFile("proof.png", photo.getvalue(), content_type="image/png")), **self.headers)
        self.assertEqual(upload.status_code, 201, upload.content[:300])
        cart = dict(self.data, hold_id=held.pk, hold_version=held.updated_at.isoformat(), payments=[payment])
        response = self.post("checkout", cart)
        self.assertEqual(response.status_code, 200, response.content[:300])
        self.assertTrue(self.post("checkout", cart).json()["duplicate"])
        self.assertFalse(StockReservation.objects.filter(warehouse=self.warehouse).exists())
        self.assertEqual(levels.get(warehouse=self.warehouse).quantity, 5)
        sale = Sale.objects.get()
        self.assertEqual(sale.total, Decimal(total))
        self.assertEqual(self.client.get(response.json()["receipt_url"]).status_code, 200)
        proof = PaymentProof.objects.get(payment__sale=sale)
        item = sale.items.get()
        form = reverse("sales:return_create", args=[sale.pk])
        ctx = self.client.get(form).context
        data = {"workspace_revision": ctx["revision"], "snapshot": ctx["snapshot"], "reason": "Extra unit",
                "refund_method": "gcash", f"qty_{item.pk}": 1, f"condition_{item.pk}": "resellable",
                f"restock_{item.pk}": "on"}
        self.assertEqual(self.client.post(form, data).status_code, 302)
        self.assertEqual(levels.get(warehouse=self.warehouse).quantity, 5)

        self.client.force_login(self.owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})
        detail = reverse("sales:payment_proof_detail", args=[proof.pk])
        ctx = self.client.get(detail).context
        self.assertRedirects(self.client.post(reverse("sales:payment_proof_approve", args=[proof.pk]), {
            "workspace_revision": ctx["revision"], "snapshot": ctx["snapshot"]}), detail)
        proof.refresh_from_db()
        self.assertEqual(proof.status, "verified")
        queue = reverse("sales:return_start")
        proposal = ReturnRequest.objects.get()
        self.client.post(queue, {"workspace_revision": self.client.get(queue).context["revision"],
                                 "decision": "approve", "proposal": proposal.pk})
        proposal.refresh_from_db()
        self.assertEqual(proposal.result.refund_amount, proposal.amount)
        self.assertEqual(levels.get(warehouse=self.warehouse).quantity, 6)
        self.assertEqual(levels.get(warehouse=self.sibling_warehouse).quantity, 2)
        for level in levels:
            moves = StockMovement.objects.filter(warehouse=level.warehouse, variant=self.variant)
            self.assertEqual(sum(move.quantity for move in moves), level.quantity)


    def pickup_owner(self):
        from django.test import Client
        from apps.stores.business_workspace_session import KEY
        owner = Client()
        owner.force_login(self.owner)
        owner.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        return owner, owner.session[KEY]["revision"], reverse("sales:drawer_pickup", args=[self.terminal.pk])

    @override_settings(ERP_UNIFIED_PERMISSIONS_ENABLED=True)
    def test_permission_editor_allows_collection_only_position(self):
        import json
        owner, _, _ = self.pickup_owner()
        url = reverse("organization:position_pages", args=[self.business.pk, self.position.pk])
        response = owner.get(url)
        self.assertEqual(response.status_code, 200)
        row = next(r for r in response.context["payload"]["rows"] if r["key"] == PAGE)
        self.assertFalse(row["reason"])
        actions = {a["key"]: a for a in row["actions"] if a["available"]}
        view = f"{POS}.terminal.view"
        receive = f"{POS}.terminal.receive_cash"
        collect = f"{POS}.terminal.collect_cash"
        self.assertFalse(actions[view]["base"])
        self.assertFalse(actions[f"{POS}.terminal.branch_history"]["requires"])
        self.assertEqual(actions[collect]["requires"], receive)
        self.assertEqual(actions[f"{POS}.terminal.checkout"]["requires"], view)
        values = {name: "allow" if name in (receive, collect) else "deny" for name in actions}
        values[PAGE] = "allow"
        data = dict(changes=json.dumps({PAGE: values}), confirm="yes", snapshot=response.context["snapshot"])
        self.assertEqual(owner.post(url, data).status_code, 302)
        actual = self.position.capability_grants.filter(is_active=True, capability__in=self.caps.values())
        self.assertEqual(set(actual.values_list("capability__action__code", flat=True)), {"collect_cash", "receive_cash"})
        self.assertEqual(self.client.get(self.pos).status_code, 403)

    def test_owner_delegates_to_branch_collector_without_terminal_access(self):
        from django.utils import timezone
        from apps.sales.models import CashierShift, CashCollection, DrawerPickup, ShiftPolicy
        from apps.stores.business_workspace_session import KEY

        JobPositionPageAccess.objects.create(position=self.position, page=self.pos_page, is_allowed=True)
        self.allow("receive_cash")
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        last = CashierShift.objects.create(terminal=self.terminal, store=self.branch, cashier=self.owner,
                                          opening=500, active=None, retained=500, counted=500, closed_at=timezone.now())
        owner, revision, url = self.pickup_owner()
        payload = dict(action="start", revision=revision, source=last.pk, job=0,
                       collector=self.staff.pk, confirm="yes")
        self.assertEqual(owner.post(url, payload).status_code, 403)
        grant = self.allow("collect_cash")
        self.assertEqual(self.client.get(self.pos).status_code, 403)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertContains(owner.get(url), f'value="{self.staff.pk}"')
        self.assertEqual(owner.post(url, dict(payload, collector="999999")).status_code, 403)
        self.assertEqual(owner.post(url, payload).status_code, 302)
        job = DrawerPickup.objects.get()
        self.assertEqual(job.collector, self.staff)
        self.assertContains(self.client.get(reverse("stores:business_workspace_home")), "assigned to you")
        self.assertContains(self.client.get(url), "Cash counted")
        finish = dict(action="finish", source=last.pk, job=job.pk, count="500", amount="300", confirm="yes",
                      revision=self.client.session[KEY]["revision"])
        self.assertEqual(owner.post(url, dict(finish, revision=revision)).status_code, 403)
        grant.is_active = False
        grant.save()
        self.assertEqual(self.client.post(url, finish).status_code, 403)
        grant.is_active = True
        grant.save()
        self.assertEqual(self.client.post(url, dict(finish, collector=self.owner.pk)).status_code, 403)
        self.assertRedirects(self.client.post(url, finish), reverse("sales:cash_collections"))
        self.assertEqual(CashCollection.objects.get().recipient, self.staff)
        self.assertEqual(CashCollection.objects.get().received, 300)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.get(reverse("sales:cash_deposits")).status_code, 403)

    def test_delegated_midshift_requires_current_grants_and_separate_receipt(self):
        from apps.sales.models import CashCollection, DrawerPickup
        from apps.stores.business_workspace_session import KEY
        JobPositionPageAccess.objects.create(position=self.position, page=self.pos_page, is_allowed=True)
        self.allow("receive_cash")
        permission = self.allow("collect_cash")
        collector = self.client
        self.client, revision, url = self.pickup_owner()
        self.client.post(self.switch, {"branch": self.branch.pk, "revision": revision})
        revision = self.client.get(self.pos).context["config"]["workspaceRevision"]
        self.headers["HTTP_X_POS_WORKSPACE"] = revision
        self.acquire()
        self.post("shift", {"action": "enable"})
        shift = self.post("shift", dict(action="shift_open", amount="500", key=str(uuid4()),
                                        ack=True, reference="first")).json()["shift"]
        self.headers["HTTP_X_POS_SHIFT"] = str(shift)
        payload = dict(action="request", amount=200, revision=revision, source=shift,
                       job=0, collector=self.staff.pk, confirm="yes")
        self.assertEqual(self.client.post(url, payload).status_code, 302)
        job = DrawerPickup.objects.get()
        data = dict(action="pickup_accept", pickup=job.pk, shift=shift, ack=True)
        self.assertEqual(self.post("shift", data).status_code, 200)
        permission.is_active = False
        permission.save()
        data["action"] = "pickup_release"
        self.assertEqual(self.post("shift", data).status_code, 403)
        self.assertFalse(CashCollection.objects.exists())
        permission.is_active = True
        permission.save()
        self.assertEqual(self.post("shift", data).status_code, 200)
        receipt = CashCollection.objects.get()
        self.assertEqual(receipt.recipient, self.staff)
        self.assertIsNone(receipt.received)
        inbox = reverse("sales:cash_collections")
        self.assertContains(collector.get(inbox), "Confirm physical count")
        self.assertEqual(collector.post(inbox, dict(collection=receipt.pk, received="200",
                         revision=collector.session[KEY]["revision"], confirm="yes")).status_code, 302)
        receipt.refresh_from_db()
        self.assertEqual(receipt.received, 200)

    def test_drawer_limits_are_owner_only_and_advisory(self):
        from apps.audit_logs.models import AuditLog
        from apps.sales.models import CashierShift, DrawerLimit, ShiftPolicy
        from apps.stores.models import BusinessEntity, Store, POSTerminal
        self.open_pos()
        self.allow("checkout")
        self.acquire()
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        shift = CashierShift.objects.create(terminal=self.terminal, store=self.branch, cashier=self.staff, opening=500)
        self.headers["HTTP_X_POS_SHIFT"] = str(shift.pk)
        owner, revision, pickup = self.pickup_owner()
        url = reverse("sales:drawer_limits", args=[self.terminal.pk])
        refresh = reverse("sales:drawer_alerts")
        headers = {"HTTP_X_WORKSPACE_REVISION": revision}
        payload = dict(enabled="on", notify="500", collect="510", urgent="520", version=0, revision=revision)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.get(refresh, {"branch": ""}, **headers).status_code, 403)
        self.assertContains(owner.get(url), "Save limits")
        self.assertEqual(owner.post(url, dict(payload, revision="stale")).status_code, 403)
        for invalid in (dict(notify=0), dict(urgent=510), dict(collect=499), dict(collect="500.111")):
            self.assertEqual(owner.post(url, dict(payload, **invalid)).status_code, 400)
        self.assertFalse(DrawerLimit.objects.exists())
        self.assertEqual(owner.post(url, payload).status_code, 302)
        self.assertEqual(owner.post(url, payload).status_code, 409)
        self.assertEqual(owner.get(refresh, {"branch": ""}).status_code, 403)
        foreign = BusinessEntity.objects.create(code="OTHER", business_name="Other")
        other = Store.objects.create(business_entity=foreign, code="OUT", name="Other store")
        terminal = POSTerminal.objects.create(store=other, code="XX", name="Foreign")
        self.assertEqual(owner.get(refresh, {"branch": other.pk}, **headers).status_code, 403)
        self.assertEqual(owner.post(reverse("sales:drawer_limits", args=[terminal.pk]), payload).status_code, 404)
        self.assertContains(owner.get(reverse("stores:business_workspace_home")), "Notify owner")
        self.assertEqual(self.post("checkout", self.data).status_code, 200)
        self.assertContains(owner.get(refresh, {"branch": self.branch.pk}, **headers), "Collection recommended")
        self.assertEqual(self.post("checkout", dict(self.data, key=str(uuid4()))).status_code, 200)
        page = owner.get(reverse("sales:cash_drawers"))
        self.assertContains(page, "Urgent collection")
        self.assertContains(page, pickup)
        self.assertEqual(self.post("checkout", dict(self.data, key=str(uuid4()))).status_code, 200)
        shift.events.create(actor=self.staff, key=uuid4(), operation="pickup", amount=31)
        self.assertNotContains(owner.get(refresh, {"branch": ""}, **headers), "Drawer alerts")
        payload.pop("enabled")
        self.assertEqual(owner.post(url, dict(payload, version=1)).status_code, 302)
        self.assertFalse(DrawerLimit.objects.get().enabled)
        self.assertEqual(AuditLog.objects.filter(module="pos_drawer_limits").count(), 2)

    def test_standalone_pickup_after_z_and_next_open(self):
        from decimal import Decimal
        from django.utils import timezone
        from apps.sales.models import CashCollection, CashierShift, DrawerPickup, ShiftPolicy, TerminalReading
        from apps.sales.shifts import handover

        self.open_pos()
        self.allow("shift_open")
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        last = CashierShift.objects.create(terminal=self.terminal, store=self.branch, cashier=self.staff, opening=500,
                                           active=None, counted=500, retained=500, closed_at=timezone.now())
        owner, revision, url = self.pickup_owner()
        reports = reverse("sales:terminal_readings", args=[self.terminal.pk])

        def close_period():
            preview = owner.get(reports).context
            response = owner.post(reports, dict(revision=revision, snapshot=preview["signature"], kind="Z", confirm="yes"))
            self.assertEqual(response.status_code, 302)
            return TerminalReading.objects.latest("pk")

        from apps.sales.drawer_limits import alerts
        from apps.sales.models import DrawerLimit
        DrawerLimit.objects.create(business=self.business, terminal=self.terminal, notify=200, collect=400, urgent=500)
        self.assertEqual(alerts(self.business)[0]["level"], 3)
        first = close_period()
        old = handover(last)
        payload = dict(action="start", confirm="yes", source=last.pk, job=0, revision=revision)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertContains(owner.get(url), "Start collection without a shift")
        self.assertEqual(owner.post(url, payload).status_code, 302)
        self.assertEqual(owner.post(url, payload).status_code, 409)
        self.assertContains(owner.get(url), "Cash counted")
        self.assertEqual(self.post("terminal_acquire", {"terminal_id": self.terminal.pk}).status_code, 409)
        job = DrawerPickup.objects.get()
        finish = dict(payload, action="finish", job=job.pk, count="500", amount="350")
        self.assertEqual(owner.post(url, dict(finish, count="480")).status_code, 409)
        self.assertEqual(owner.post(url, finish).status_code, 302)
        self.assertEqual(owner.post(url, finish).status_code, 409)
        self.assertEqual(CashierShift.objects.count(), 1)
        self.assertEqual(CashCollection.objects.get().received, 350)
        self.assertEqual(Decimal(handover(last)["balance"]), 150)
        self.assertEqual(alerts(self.business), [])
        second = close_period()
        self.assertEqual(Decimal(second.snapshot["pickup_total"]), 350)
        self.assertEqual(second.snapshot["count"], 0)
        self.assertFalse(second.shifts.exists())
        first.refresh_from_db()
        self.assertEqual(first.snapshot["pickups"], [])
        self.assertContains(owner.get(reports), "No tracked shifts")
        last.events.create(actor=self.staff, key=uuid4(), operation="recount", amount=145)
        pending = handover(last)
        self.assertTrue(pending["pending"])
        self.assertEqual(Decimal(pending["balance"]), 150)
        last.events.create(actor=self.owner, key=uuid4(), operation="verified", amount=150)
        self.acquire()
        opening = dict(action="shift_open", ack=True, reference=old["reference"], key=str(uuid4()))
        self.assertEqual(self.post("shift", opening).status_code, 400)
        self.assertEqual(self.post("shift", dict(opening, reference=handover(last)["reference"])).status_code, 200)
        self.assertEqual(CashierShift.objects.get(active=True).opening, 150)

    def test_cashier_requests_owner_pickup_and_waits_for_collector(self):
        from apps.sales.models import CashCollection, CashierShift, DrawerPickup, ShiftPolicy
        from apps.sales.shifts import reading
        self.open_pos()
        self.allow("checkout")
        self.acquire()
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        shift = CashierShift.objects.create(terminal=self.terminal, store=self.branch, cashier=self.staff, opening=500)
        self.headers["HTTP_X_POS_SHIFT"] = str(shift.pk)
        owner, revision, url = self.pickup_owner()
        request = dict(action="pickup_request", shift=shift.pk, amount="300", recipient=str(self.owner.pk), key=str(uuid4()))
        self.assertEqual(self.post("shift", request).status_code, 403)
        self.allow("handover_cash")
        options = self.post("shift", dict(action="pickup_options", shift=shift.pk)).json()["collectors"]
        self.assertEqual([u["id"] for u in options], [str(self.owner.pk)])
        for bad in (dict(amount="0"), dict(amount="501"), dict(recipient=str(self.staff.pk)),
                    dict(recipient="999999")):
            self.assertEqual(self.post("shift", dict(request, **bad)).status_code, 400)
        self.assertFalse(DrawerPickup.objects.exists())
        self.assertTrue(self.post("shift", request).json()["pickup"]["waiting"])
        self.assertEqual(self.post("shift", request).status_code, 400)
        job = DrawerPickup.objects.get()
        self.assertContains(owner.get(reverse("stores:business_workspace_home")), "Review cashier request")
        self.assertContains(owner.get(url), "Ready to collect")
        accept = dict(action="pickup_accept", pickup=job.pk, shift=shift.pk, ack=True)
        self.assertEqual(self.post("shift", accept).status_code, 400)
        self.assertEqual(self.post("checkout", self.data).status_code, 200)
        ready = dict(action="ready", job=job.pk, source=shift.pk, revision=revision, confirm="yes")
        self.assertEqual(owner.post(url, ready).status_code, 302)
        self.assertFalse(self.post("shift", dict(action="status")).json()["pickup"]["waiting"])
        self.assertTrue(self.post("shift", accept).json()["pickup"]["paused"])
        self.assertEqual(self.post("shift", dict(accept, action="pickup_release")).status_code, 200)
        self.assertEqual(self.post("shift", request).status_code, 400)
        self.assertEqual(CashCollection.objects.get().recipient, self.owner)
        self.assertIsNone(CashCollection.objects.get().received)
        self.assertEqual(float(reading(shift)["Expected cash"]), 210)

    def test_midshift_pickup_locks_only_after_acceptance(self):
        from decimal import Decimal
        from apps.sales.models import CashCollection, CashierShift, DrawerPickup, ShiftPolicy
        from apps.sales.shifts import reading
        self.open_pos()
        self.allow("checkout")
        self.acquire()
        ShiftPolicy.objects.create(business=self.business, enabled=True)
        shift = CashierShift.objects.create(terminal=self.terminal, store=self.branch, cashier=self.staff, opening=500)
        self.headers["HTTP_X_POS_SHIFT"] = str(shift.pk)
        owner, revision, url = self.pickup_owner()
        payload = dict(action="request", confirm="yes", source=shift.pk, job=0, revision=revision, amount="310")
        self.assertEqual(owner.post(url, payload).status_code, 302)
        job = DrawerPickup.objects.get()
        self.assertEqual(self.post("checkout", self.data).status_code, 200)
        data = dict(action="pickup_accept", pickup=job.pk, shift=shift.pk, ack=True)
        self.assertEqual(self.post("shift", data).status_code, 403)
        self.allow("handover_cash")
        self.assertTrue(self.post("shift", data).json()["pickup"]["paused"])
        charge = dict(self.data, key=str(uuid4()))
        self.assertEqual(self.post("checkout", charge).status_code, 400)
        self.assertEqual(self.post("shift", dict(action="cash_in")).status_code, 400)
        self.assertEqual(self.post("shift", dict(data, action="pickup_release")).status_code, 200)
        self.assertEqual(self.post("shift", dict(data, action="pickup_release")).status_code, 403)
        self.assertEqual(Decimal(reading(shift)["Expected cash"]), 200)
        row = CashCollection.objects.get()
        self.assertIsNone(row.received)
        self.assertEqual(owner.post(reverse("sales:cash_collections"), dict(
            collection=row.pk, received="310", revision=revision, confirm="yes")).status_code, 302)
        self.assertEqual(self.post("checkout", charge).status_code, 200)
        self.assertEqual(Decimal(reading(shift)["Expected cash"]), 210)
        self.assertEqual(owner.post(url, dict(payload, amount="50")).status_code, 302)
        next_job = DrawerPickup.objects.latest("pk")
        self.assertEqual(owner.post(url, dict(payload, job=next_job.pk, action="cancel", note="Postponed")).status_code, 302)
        self.assertEqual(Decimal(reading(shift)["Expected cash"]), 210)
        self.assertEqual(Sale.objects.count(), 2)

    def test_terminal_invoice_readiness_is_a_nonallocating_preflight(self):
        self.open_pos()
        self.allow("checkout")
        url = reverse("sales:api_terminal_options")
        with self.settings(ERP_INVOICE_BUSINESS_IDS={self.business.pk}):
            missing = self.client.get(url).json()["terminals"][0]
            self.assertTrue(missing["in_use"])
            self.assertIn("No active", missing["invoice"])
            self.assertEqual(self.post("terminal_acquire", {"terminal_id": self.terminal.pk}).status_code, 409)
            series = self.invoice_range("terminal", 101, 101)
            ready = self.client.get(url).json()["terminals"][0]
            self.assertFalse(ready["in_use"])
            self.assertEqual(ready["invoice"], "")
            self.acquire()
            series.refresh_from_db()
            self.assertEqual(series.next_number, 101)
            self.assertEqual(self.post("checkout", self.data).status_code, 200)
            self.assertIn("exhausted", self.client.get(url).json()["terminals"][0]["invoice"])

    def test_owner_shift_to_personal_collection_and_bank_match(self):
        from decimal import Decimal
        from django.utils import timezone
        from apps.sales.models import CashCollection, CashDeposit, CashierShift, TerminalReading
        from apps.stores.business_workspace_session import KEY

        self.client.force_login(self.owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk, "revision": self.client.session[KEY]["revision"]})
        revision = self.client.get(self.pos).context["config"]["workspaceRevision"]
        self.headers["HTTP_X_POS_WORKSPACE"] = revision
        self.acquire()
        self.assertTrue(self.post("shift", {"action": "enable"}).json()["enabled"])
        opened = self.post("shift", dict(action="shift_open", amount="500", key=str(uuid4()),
                                         ack=True, reference="first")).json()
        self.headers["HTTP_X_POS_SHIFT"] = str(opened["shift"])
        self.assertEqual(self.post("checkout", self.data).status_code, 200)
        self.assertEqual(Sale.objects.get().total, 10)
        readings = reverse("sales:terminal_readings", args=[self.terminal.pk])

        def save_reading(kind):
            preview = self.client.get(readings).context
            payload = dict(revision=revision, snapshot=preview["signature"], kind=kind, confirm="yes")
            self.assertEqual(self.client.post(readings, payload).status_code, 302)
            return TerminalReading.objects.get(kind=kind).snapshot

        self.assertEqual(Decimal(save_reading("X")["sales"]), 10)
        current = self.post("shift", {"action": "status"}).json()
        close = dict(action="shift_close", amount="510", shift=opened["shift"], version=current["version"],
                     key=str(uuid4()), mode="retain", portion="100", recipient=str(self.owner.pk), ack=True)
        self.start_count(close)
        self.assertTrue(self.post("shift", close).json()["closed"]["personal"])
        collection = CashCollection.objects.get(shift_id=opened["shift"])
        self.assertEqual((collection.received, collection.shift.retained), (410, 100))
        self.assertEqual(self.post("checkout", dict(self.data, key=str(uuid4()))).status_code, 403)
        closed = save_reading("Z")
        self.assertEqual(Decimal(closed["variance"]), 0)
        self.assertEqual(Decimal(closed["collected"]), 410)
        url = reverse("sales:cash_deposits")
        self.assertContains(self.client.get(url), "Available · 1")
        outstanding = reverse("sales:outstanding_cash")
        self.assertContains(self.client.get(reverse("sales:cash_drawers")), outstanding)
        self.assertContains(self.client.get(outstanding), "410.00")
        common = dict(revision=revision, confirm="yes")
        slip = dict(common, action="deposit", collection=[collection.pk], deposited_on=timezone.localdate(),
                    account="Bank 1234", reference="D100", amount="410")
        self.assertEqual(self.client.post(url, slip).status_code, 302)
        self.assertEqual(self.client.post(url, slip).status_code, 409)
        deposit = CashDeposit.objects.get(business=self.business)
        self.assertContains(self.client.get(outstanding, {"status": "pending"}), "D100")
        check = dict(common, action="check", deposit=deposit.pk, latest=0, reference="CR100",
                     posted_on=timezone.localdate(), credited="410")
        self.assertEqual(self.client.post(url, check).status_code, 302)
        self.assertContains(self.client.get(url, {"status": "matched"}), "CR100")
        self.assertContains(self.client.get(outstanding), "No outstanding items")
        self.acquire()
        handover = self.post("shift", {"action": "status"}).json()["handover"]
        self.assertEqual(Decimal(handover["balance"]), 100)
        self.assertEqual(self.post("shift", dict(action="shift_open", ack=True, key=str(uuid4()),
                                                 reference=handover["reference"])).status_code, 200)
        self.assertEqual(CashierShift.objects.get(active=True).opening, 100)
        self.assertEqual(TerminalReading.objects.get(kind="Z").snapshot, closed)

    def test_owner_second_business_checkout_uses_selected_business_only(self):
        from apps.accounts.business_access import create_business_entity
        from apps.accounts.models import UserStoreAssignment
        from apps.stores.business_workspace_session import KEY
        from apps.stores.models import Store
        from .entitlements import module_status

        first = create_business_entity(owner=self.owner, code="FIRST", registered_name="First retail")
        primary = Store.objects.create(business_entity=first, code=self.branch.code, name="First main")
        UserStoreAssignment.objects.create(user=self.owner, store=primary)
        self.owner.store = primary
        self.owner.save(update_fields=["store"])
        UserStoreAssignment.objects.filter(user=self.owner, store=self.branch).delete()
        self.client.force_login(self.owner)
        select = reverse("stores:business_workspace_select")
        self.client.post(select, {"business": self.business.pk})
        self.assertEqual(self.client.get(self.pos).status_code, 403)
        response = self.client.post(self.switch, {
            "branch": self.branch.pk, "revision": self.client.session[KEY]["revision"],
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(module_status(business_id=self.business.pk, key=POS, branch_id=self.branch.pk,
                                      operator_id=self.owner.pk).ready)
        self.assertContains(self.client.get(reverse("stores:store_management")), self.pos)
        response = self.client.get(self.pos)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["active_store"], self.branch)
        self.headers["HTTP_X_POS_WORKSPACE"] = response.context["config"]["workspaceRevision"]
        self.acquire()
        self.assertTrue(self.post("shift", {"action": "enable"}).json()["enabled"])
        self.assertFalse(self.post("shift", {"action": "disable"}).json()["enabled"])
        result = self.post("checkout", self.data)
        self.assertEqual(result.status_code, 200, result.content[:300])
        sale = Sale.objects.get()
        self.assertEqual((sale.store, sale.warehouse, sale.terminal), (self.branch, self.warehouse, self.terminal))
        self.assertContains(self.client.get(result.json()["receipt_url"]), sale.number)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.store_id, primary.pk)
        self.assertFalse(UserStoreAssignment.objects.filter(user=self.owner, store=self.branch).exists())
        self.client.post(select, {"business": first.pk})
        self.client.post(self.switch, {"branch": primary.pk})
        self.assertEqual(self.post("checkout", self.data).status_code, 403)
        self.assertEqual(Sale.objects.count(), 1)


    def test_receipt_shortcut_independent_of_checkout(self):
        _, grants = self.sales_access("transactions", "view_branch", "receipt_view")
        self.open_pos()
        sale = Sale.objects.create(store=self.branch, warehouse=self.warehouse, cashier=self.staff,
                                   subtotal=25, total=25, number="REPRINT-001")
        detail = reverse("sales:sale_detail", args=[sale.pk])
        receipt = reverse("sales:receipt_copy", args=[sale.pk])
        self.assertContains(self.client.get(detail), "No invoice issued")
        grant = grants["receipt_view"]
        self.assertContains(self.client.get(detail), f'href="{receipt}"')
        sale.cashier = self.owner
        sale.save(update_fields=["cashier"])
        self.assertNotContains(self.client.get(detail), "View receipt")
        sale.cashier = self.staff
        sale.save(update_fields=["cashier"])
        grant.delete()
        self.assertNotContains(self.client.get(detail), "View receipt")
        self.assertEqual(self.client.get(receipt).status_code, 403)
        self.allow("checkout")
        self.assertEqual(self.client.get(reverse("sales:receipt", args=[sale.pk])).status_code, 404)


    def test_foreign_unit_blocks_pos_lookup_search_and_checkout(self):
        from apps.catalog.models import Product, UnitOfMeasurement
        self.allow("checkout")
        self.open_pos()
        self.acquire()
        unit = UnitOfMeasurement.objects.create(business_entity=self.other, name="Foreign selling", abbreviation="frs")
        Product.objects.filter(pk=self.variant.product_id).update(selling_unit=unit)
        lookup = self.client.get(reverse("sales:api_lookup"), {"code": self.variant.sku})
        self.assertEqual(lookup.status_code, 404)
        search = self.client.get(reverse("sales:api_search"), {"q": self.variant.sku})
        self.assertEqual(search.json()["results"], [])
        self.assertEqual(self.post("checkout", self.data).status_code, 400)
        self.assertFalse(Sale.objects.exists())

    @override_settings(ERP_STORE_PROMOTIONS_ENABLED=True)
    def test_pos_uses_branch_promotion_without_editor_grant_and_rechecks_plan(self):
        from apps.promotions.models import Promotion
        from django.utils import timezone
        key = "aes.retail.promotions"
        self.plan.modules.add(*required_modules(key, deployment_catalog()))
        self.allow("checkout")
        self.open_pos()
        self.acquire()
        today = timezone.localdate()
        offer = Promotion.objects.create(business_entity=self.business, name="Branch special", discount_type="percent",
                                         discount_value=10, starts_on=today, ends_on=today)
        offer.products.add(self.variant.product)
        offer.stores.add(self.sibling)
        self.assertEqual(self.post("preview", self.data).json()["totals"]["discount_total"], "0.00")
        offer.stores.set([self.branch])
        self.assertEqual(self.post("preview", self.data).json()["totals"]["discount_total"], "1.00")
        self.plan.modules.remove(key)
        self.assertEqual(self.post("preview", self.data).json()["totals"]["discount_total"], "0.00")
        self.plan.modules.add(key)
        self.assertEqual(self.post("checkout", self.data).status_code, 200)
        self.assertEqual(Sale.objects.get().promotion_discount_total, 1)


class TerminalSnapshotTests(TestCase):
    def test_offsetting_cent_errors_and_split_payments(self):
        from decimal import Decimal
        from django.utils import timezone
        from apps.accounts.models import User
        from apps.sales.models import CashierShift, Payment
        from apps.sales.readings import snapshot
        from apps.stores.models import BusinessEntity, Store, Warehouse

        business = BusinessEntity.objects.create(code="SHOP", business_name="Shop")
        store = Store.objects.create(business_entity=business, code="S", name="Shop")
        terminal = POSTerminal.objects.create(store=store, code="01", name="Main")
        warehouse = Warehouse.objects.create(store=store, code="W", name="Stock")
        cashier = User.objects.create(username="cashier")
        shift = CashierShift.objects.create(terminal=terminal, store=store, cashier=cashier,
                                            opening=0, counted=10, retained=0, active=None, closed_at=timezone.now())
        first, second = [
            Sale.objects.create(terminal=terminal, store=store, warehouse=warehouse, shift=shift,
                                cashier=cashier, number=number, total=10, subtotal=10)
            for number in ("S1", "S2")
        ]
        Payment.objects.create(sale=first, method="cash", amount="9.99")
        card = Payment.objects.create(sale=second, method="credit_card", amount="10.01")
        self.assertTrue(snapshot(business, terminal, [shift])["block"])
        card.amount = 10
        card.save()
        self.assertEqual(Decimal(snapshot(business, terminal, [shift])["sales"]), 20)
        Payment.objects.create(sale=first, method="credit_card", amount="0.01")
        result = snapshot(business, terminal, [shift])
        self.assertFalse(result["block"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(Decimal(result["payments"]["Credit card"]), Decimal("10.01"))


@override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, ERP_STORE_SALES_READ_ENABLED=True,
                   ERP_STORE_POS_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
class DrawerHistoryTests(TestCase):
    @override_settings(TIME_ZONE="Asia/Manila")
    def test_filter_includes_local_midnight_through_last_microsecond(self):
        from datetime import datetime, timedelta, timezone as tz
        from unittest.mock import patch
        from apps.accounts.models import User
        from apps.sales.models import CashierShift
        from apps.stores.models import BusinessEntity, Store

        owner = User.objects.create(username="owner")
        business = BusinessEntity.objects.create(code="B", business_name="Shop", primary_owner=owner)
        store = Store.objects.create(business_entity=business, code="S", name="Shop")
        terminal = POSTerminal.objects.create(store=store, code="01", name="Main")
        start = datetime(2026, 12, 27, 16, tzinfo=tz.utc)
        end = start + timedelta(days=1)
        tick = timedelta(microseconds=1)
        for instant in (start - tick, start, end - tick, end):
            CashierShift.objects.create(terminal=terminal, store=store, cashier=owner,
                                        opening=0, active=None, closed_at=instant)
        self.client.force_login(owner)
        with patch("apps.sales.drawers.context", return_value=(None, business)):
            response = self.client.get(reverse("sales:drawer_history", args=[terminal.pk]),
                                       {"start": "2026-12-28", "end": "2026-12-28"})
        self.assertEqual([row.closed_at for row in response.context["page"]], [end - tick, start])


    def test_closed_history_filters_pagination_and_tenant_scope(self):
        from datetime import timedelta
        from unittest.mock import patch
        from django.utils import timezone
        from apps.accounts.models import User
        from apps.sales.models import CashierShift
        from apps.stores.business_workspace_session import Workspace
        from apps.stores.models import BusinessEntity, Store

        owner = User.objects.create(username="operator")
        business = BusinessEntity.objects.create(code="SHOP", business_name="Shop", primary_owner=owner)
        store = Store.objects.create(business_entity=business, code="S", name="Shop")
        terminal = POSTerminal.objects.create(store=store, code="01", name="Main")
        other = BusinessEntity.objects.create(code="OTHER", business_name="Other")
        foreign = Store.objects.create(business_entity=other, code="F", name="Foreign")
        outside = POSTerminal.objects.create(store=foreign, code="02", name="Other till")
        now = timezone.now()
        today = timezone.localdate(now).isoformat()
        fields = dict(terminal=terminal, store=store, cashier=owner, opening=50)
        fields.update(active=None, closed_at=now)
        CashierShift.objects.create(**dict(fields, closed_at=now - timedelta(days=2)), recipient="Earlier")
        CashierShift.objects.bulk_create([CashierShift(**fields) for _ in range(20)])
        CashierShift.objects.create(**fields, counted=98, retained=50, recipient="Supervisor",
                                    summary={"Expected cash": "100.00", "Variance": "-2.00"})
        CashierShift.objects.create(**dict(fields, store=foreign), recipient="Wrong branch")
        self.client.force_login(owner)
        url = reverse("sales:drawer_history", args=[terminal.pk])
        query = dict(start=today, end=today, cashier="OPER")
        with patch("apps.sales.drawers.current_workspace", return_value=Workspace(business.pk, None, "test")), \
                patch("apps.sales.drawers.module_status") as status:
            status.return_value.entitled = True
            dashboard = self.client.get(reverse("sales:cash_drawers"))
            self.assertContains(dashboard, "Last close · Short -2.00")
            self.assertContains(dashboard, url)
            CashierShift.objects.create(**dict(fields, active=True, closed_at=None))
            response = self.client.get(url, query)
            self.assertContains(response, "21 closed shifts")
            self.assertContains(response, "Short -2.00")
            self.assertContains(response, "48.00")
            self.assertContains(response, "Supervisor")
            self.assertContains(response, "cashier=OPER")
            self.assertNotContains(response, "Wrong branch")
            self.assertNotContains(response, "Balanced")
            self.assertContains(self.client.get(url, dict(query, page=2)), "Page 2 of 2")
            self.assertContains(self.client.get(url), "22 closed shifts")
            self.assertContains(self.client.get(url, {"cashier": "absent"}), "No closed shifts")
            self.assertContains(self.client.get(url, {"start": today, "end": "2000-01-01"}), "end date must")
            self.assertEqual(self.client.get(reverse("sales:drawer_history", args=[outside.pk])).status_code, 404)
            self.assertEqual(self.client.post(url).status_code, 405)
            status.return_value.entitled = False
            self.assertEqual(self.client.get(url).status_code, 403)
            status.return_value.entitled = True
            self.client.force_login(User.objects.create(username="personnel", email="personnel@example.org"))
            self.assertEqual(self.client.get(url).status_code, 403)


@override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, ERP_STORE_SALES_READ_ENABLED=True,
                   ERP_STORE_POS_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
class CollectionPermissionTests(TestCase):
    MODULE = "aes.retail.inventory"

    def test_position_grant_and_revocation_control_recipient_choices(self):
        from apps.sales import collections
        from apps.sales.models import CashierShift
        from apps.stores.business_workspace_session import Workspace
        from . import test_combined_authorization_integration as combined
        combined.CombinedAuthorizationIntegrationTests.setUp(self)
        self.plan.modules.add(*required_modules(POS, deployment_catalog()))
        terminal = POSTerminal.objects.create(store=self.branch, code="01", name="Main")
        shift = CashierShift.objects.create(store=self.branch, terminal=terminal, cashier=self.owner, opening=100)
        scope = Workspace(self.business.pk, self.branch.pk, "revision")
        page, _ = RegisteredPage.objects.update_or_create(
            key=PAGE, defaults={"module_id": POS, "label": "POS Terminal", "is_active": True})
        for name in BY_KEY[PAGE].routes:
            PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
        JobPositionPageAccess.objects.create(position=self.position, page=page, is_allowed=True)
        resource, _ = ModuleResource.objects.get_or_create(module_id=POS, code="terminal", defaults={"name": "Terminal"})

        def grant(code):
            action, _ = CapabilityAction.objects.get_or_create(code=code, defaults={"name": code})
            cap, _ = ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
            return JobPositionCapability.objects.create(position=self.position, capability=cap)

        grant("view")
        self.assertEqual(collections.recipients(scope, self.branch, shift, self.owner), [self.owner])
        permission = grant("receive_cash")
        self.assertEqual(collections.recipients(scope, self.branch, shift, self.owner), [self.owner, self.staff])
        permission.is_active = False
        permission.save()
        self.assertEqual(collections.recipients(scope, self.branch, shift, self.owner), [self.owner])
