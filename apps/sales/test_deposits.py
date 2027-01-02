from contextlib import nullcontext
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.audit_logs.models import AuditLog
from apps.stores.business_workspace_session import Workspace
from apps.stores.models import BusinessEntity, POSTerminal, Store
from . import collections, deposits
from .models import CashCollection, CashDeposit, CashierShift


@override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, ERP_STORE_SALES_READ_ENABLED=True,
                   ERP_STORE_POS_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
class DepositTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create(username="owner", email="owner@example.org")
        self.staff = User.objects.create(username="staff", email="staff@example.org")
        self.business = BusinessEntity.objects.create(code="B", business_name="Shop", primary_owner=self.owner)
        self.branch = Store.objects.create(business_entity=self.business, code="N", name="North")
        self.till = POSTerminal.objects.create(store=self.branch, code="01", name="Till")
        self.scope = Workspace(self.business.pk, None, "live")
        self.enterContext(patch.object(collections, "current_workspace", return_value=self.scope))
        self.enterContext(patch.object(collections, "coordinated_runtime_transaction", return_value=nullcontext(self.business)))
        self.entitlement = self.enterContext(patch("apps.sales.drawers.module_status"))
        self.entitlement.return_value.entitled = True
        self.client.force_login(self.owner)
        self.url = reverse("sales:cash_deposits")
        self.row = self.cash(self.till)
        self.today = timezone.localdate()
        self.slip = dict(action="deposit", revision="live", confirm="yes", collection=[self.row.pk],
                         deposited_on=self.today, account="Bank 1234", reference="Slip-01", amount="91.25")

    def cash(self, terminal, received=Decimal("91.25")):
        shift = CashierShift.objects.create(store=terminal.store, terminal=terminal, cashier=self.staff,
                                            closed_by=self.staff, opening=100, counted=100, retained="8.75",
                                            closed_at=timezone.now(), active=None)
        return CashCollection.objects.create(shift=shift, business=terminal.store.business_entity,
                                             recipient=self.owner, expected="91.25", received=received,
                                             acknowledged_at=timezone.now() if received is not None else None)

    def post(self, data, status):
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, status, response.content[:180])

    def report(self, **filters):
        with patch("apps.sales.drawers.current_workspace", return_value=self.scope):
            return self.client.get(reverse("sales:outstanding_cash"), filters)

    def test_outstanding_tracks_single_stage_per_amount(self):
        initial = self.report()
        self.assertContains(initial, "Ready to deposit")
        self.assertEqual(initial.context["groups"]["available"]["totals"], {"₱": Decimal("91.25")})
        self.post(self.slip, 302)
        deposit = CashDeposit.objects.get()
        pending = self.report()
        self.assertEqual(pending.context["page"].paginator.count, 1)
        self.assertEqual(pending.context["groups"]["pending"]["count"], 1)
        self.assertContains(pending, "Slip-01")
        check = dict(action="check", revision="live", confirm="yes", deposit=deposit.pk, latest=0,
                     posted_on=self.today, reference="STMT1", credited="90", note="Short credit")
        self.post(check, 302)
        self.assertContains(self.report(status="difference"), "-1.25")
        self.post(dict(check, latest=deposit.checks.get().pk, credited="91.25"), 302)
        self.assertContains(self.report(), "No outstanding items")

    def test_outstanding_approval_void_and_branch_isolation(self):
        from .models import CollectionReview
        self.post(self.slip, 302)
        self.post(dict(action="void", deposit=CashDeposit.objects.get().pk, revision="live", latest=0,
                       confirm="yes", note="Wrong slip"), 302)
        self.cash(self.till, None)
        short = self.cash(self.till, Decimal("80"))
        snapshot = self.report()
        self.assertContains(snapshot, "-11.25")
        self.assertEqual(snapshot.context["groups"]["receipt"]["count"], 1)
        self.assertEqual(snapshot.context["groups"]["available"]["count"], 1)
        CollectionReview.objects.create(collection=short, approved=True, recount=85, investigator=self.staff,
                                        reviewer=self.owner, decided_at=timezone.now())
        other = Store.objects.create(business_entity=self.business, code="S", name="=SUM(2)", currency_symbol="$")
        self.cash(POSTerminal.objects.create(store=other, code="02", name="Other"))
        totals = self.report().context["groups"]["available"]["totals"]
        self.assertEqual(totals, {"₱": Decimal("176.25"), "$": Decimal("91.25")})
        self.assertEqual(self.report(branch=self.branch.pk, status="available").context["page"].paginator.count, 2)
        csv = self.report(format="csv", branch=other.pk, status="available").content.decode()
        self.assertIn("'=SUM(2)", csv)
        self.assertNotIn("North", csv)
        self.assertEqual(len(csv.splitlines()), 2)
        self.assertEqual(self.report(branch="999999").status_code, 403)
        self.assertEqual(self.report(status="unknown").status_code, 403)
        self.entitlement.return_value.entitled = False
        self.assertEqual(self.report(format="csv").status_code, 403)
        self.entitlement.return_value.entitled = True
        self.client.force_login(self.staff)
        self.assertEqual(self.report().status_code, 403)

    def test_outstanding_pickups_use_release_time_and_export_all_pages(self):
        from .models import DrawerPickup
        now = timezone.now()
        shift = CashierShift.objects.create(store=self.branch, terminal=self.till, cashier=self.staff, opening=500)
        for standalone, source in [(True, self.row.shift), (False, shift)]:
            job = DrawerPickup.objects.create(terminal=self.till, source=source, collector=self.owner,
                                               standalone=standalone, active=None, amount=5, completed_at=now)
            CashCollection.objects.create(shift=source, pickup=job, close_slot=None, business=self.business,
                                          recipient=self.owner, expected=5, received=5, acknowledged_at=now)
        report = self.report()
        self.assertContains(report, "Standalone")
        self.assertContains(report, "Mid-shift")
        self.assertEqual(report.context["groups"]["available"]["totals"]["₱"], Decimal("101.25"))
        self.assertEqual(report.context["page"].object_list[-1]["recorded"], now)
        for _ in range(23):
            self.cash(self.till)
        self.assertEqual(len(self.report(page=2).context["page"]), 1)
        self.assertEqual(len(self.report(format="csv").content.splitlines()), 27)

    def test_whole_collection_batch_and_statement_history(self):
        other = self.cash(self.till)
        self.assertContains(self.client.get(self.url), "Available · 2")
        data = dict(self.slip, collection=[self.row.pk, other.pk], amount="182.50")
        self.post(data, 302)
        self.post(data, 409)
        deposit = CashDeposit.objects.get()
        self.assertEqual(deposit.amount, Decimal("182.50"))
        self.assertEqual(deposit.allocations.count(), 2)
        self.assertContains(self.client.get(self.url, {"status": "pending"}), "Slip-01")
        check = dict(action="check", revision="live", confirm="yes", deposit=deposit.pk, latest=0,
                     posted_on=self.today, reference="STMT1", credited="182.49")
        self.post(check, 400)
        check["note"] = "One cent short"
        self.post(check, 302)
        self.post(check, 409)
        self.assertContains(self.client.get(self.url, {"status": "difference"}), "One cent short")
        check["latest"] = deposit.checks.get().pk
        self.post(dict(action="void", revision="live", confirm="yes", deposit=deposit.pk,
                       latest=check["latest"], note="void"), 400)
        self.post(dict(check, credited="182.50", note="Bank corrected credit"), 302)
        self.post(dict(check, latest=deposit.checks.latest("pk").pk), 409)
        final = self.client.get(self.url, {"status": "matched"})
        self.assertContains(final, "Bank corrected credit")
        self.assertContains(final, "One cent short")
        self.assertNotContains(final, "Save comparison")
        self.assertEqual(AuditLog.objects.filter(module="pos_deposits").count(), 3)
        self.assertFalse(deposits.available(self.business).exists())

    def test_void_releases_cash_and_references_cannot_be_reused(self):
        self.post(self.slip, 302)
        first = CashDeposit.objects.get()
        void = dict(action="void", deposit=first.pk, revision="live", latest=0, confirm="yes", note="Wrong slip")
        self.post(void, 302)
        self.post(void, 409)
        self.assertContains(self.client.get(self.url, {"status": "void"}), "Wrong slip")
        self.assertIsNone(first.allocations.get().active)
        self.post(self.slip, 409)
        self.post(dict(self.slip, reference="S2"), 302)
        check = dict(action="check", deposit=CashDeposit.objects.latest("pk").pk, revision="live", latest=0,
                     confirm="yes", posted_on=self.today, reference="BankA", credited="91.25")
        self.post(check, 302)
        self.post(dict(self.slip, collection=[self.cash(self.till).pk], reference="S3"), 302)
        self.post(dict(check, deposit=CashDeposit.objects.latest("pk").pk, reference="banka"), 409)

    def test_pending_and_unresolved_cash_blocked_then_use_approved_recount(self):
        pending = self.cash(self.till, None)
        short = self.cash(self.till, Decimal("90"))
        for row in (pending, short):
            self.post(dict(self.slip, collection=[row.pk]), 409)
        short.reviews.create(investigator=self.staff, recount=89, findings="Recounted",
                             reviewer=self.owner, approved=True, decided_at=timezone.now(), reason="Confirmed")
        self.post(dict(self.slip, collection=[short.pk]), 400)
        self.post(dict(self.slip, collection=[short.pk], amount="89"), 302)
        self.assertEqual(CashDeposit.objects.get().amount, 89)

    def test_scope_dates_and_duplicate_selections(self):
        self.post(dict(self.slip, revision="stale"), 403)
        self.post(dict(self.slip, deposited_on=self.today + timedelta(days=1)), 400)
        self.post(dict(self.slip, collection=[self.row.pk, self.row.pk]), 409)
        sibling = Store.objects.create(business_entity=self.business, code="S", name="South")
        other = self.cash(POSTerminal.objects.create(store=sibling, code="02", name="Till"))
        self.post(dict(self.slip, collection=[self.row.pk, other.pk], amount="182.50"), 409)
        tenant = BusinessEntity.objects.create(code="F", business_name="Foreign")
        store = Store.objects.create(business_entity=tenant, code="X", name="Foreign store")
        outside = self.cash(POSTerminal.objects.create(store=store, code="03", name="Outside"))
        self.post(dict(self.slip, collection=[outside.pk]), 409)
        self.assertNotContains(self.client.get(self.url), "Foreign store")
        self.assertNotIn(b"Foreign store", self.report(format="csv").content)
        self.assertEqual(self.report(branch=store.pk).status_code, 403)
        self.assertEqual(self.client.get(self.url, {"branch": store.pk}).status_code, 403)
        self.entitlement.return_value.entitled = False
        self.post(self.slip, 403)
        self.entitlement.return_value.entitled = True
        self.client.force_login(self.staff)
        self.post(self.slip, 403)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertFalse(CashDeposit.objects.exists())


    def test_registered_bank_is_linked_and_wrong_label_rejected(self):
        from apps.treasury.models import FundAccount
        bank = FundAccount.objects.create(store=self.branch, name="Registered bank", kind="bank")
        self.post(self.slip, 400)
        self.post(dict(self.slip, account=bank.name), 302)
        self.assertEqual(CashDeposit.objects.get().bank_account_id, bank.pk)

    def test_legacy_correction_preserves_history_and_credits_only_once(self):
        from types import SimpleNamespace
        from uuid import uuid4
        from apps.treasury.models import FundAccount, FundEntry
        from apps.treasury import services

        self.post(self.slip, 302)
        deposit = CashDeposit.objects.get()
        self.post(dict(action="check", revision="live", confirm="yes", deposit=deposit.pk,
                       latest=0, posted_on=self.today, reference="STMT1", credited="91.25"), 302)
        bank = FundAccount.objects.create(store=self.branch, name="Actual bank", kind="bank")
        sibling = Store.objects.create(business_entity=self.business, code="S", name="South")
        wrong = FundAccount.objects.create(store=sibling, name="Other bank", kind="bank")
        payload = dict(action="correct_bank", revision="live", confirm="yes", deposit=deposit.pk,
                       bank_account=bank.pk, note="Wrong original label", evidence="STMT1")
        self.post(dict(payload, bank_account=wrong.pk), 400)
        self.post(dict(payload, evidence=""), 400)
        self.client.force_login(self.staff)
        self.post(payload, 403)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.url, {"status": "matched"}), "Correct deposit destination")
        self.post(payload, 302)
        self.post(payload, 409)
        deposit.refresh_from_db()
        self.assertEqual(deposit.account, self.slip["account"])
        self.assertEqual(deposit.bank_account_id, bank.pk)
        self.assertEqual(deposit.amount, Decimal("91.25"))
        self.assertEqual(deposit.allocations.get().collection_id, self.row.pk)
        self.assertEqual(deposit.checks.get().reference, "STMT1")
        self.assertEqual(bank.balance, 0)
        self.assertFalse(FundEntry.objects.exists())
        bank.name = "Renamed bank"
        bank.save(update_fields=["name"])
        scope = SimpleNamespace(business_id=self.business.pk, branch_id=self.branch.pk)
        key = uuid4()
        entry = services.import_deposit(scope, self.owner, deposit_id=deposit.pk, account_id=bank.pk, key=key)
        self.assertEqual(services.import_deposit(scope, self.owner, deposit_id=deposit.pk, account_id=bank.pk, key=key), entry)
        with self.assertRaises(services.TreasuryError):
            services.import_deposit(scope, self.owner, deposit_id=deposit.pk, account_id=bank.pk, key=uuid4())
        self.assertEqual(bank.balance, Decimal("91.25"))
        self.assertEqual(FundEntry.objects.count(), 1)


@skipUnlessDBFeature("has_select_for_update")
@override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, ERP_STORE_SALES_READ_ENABLED=True,
                   ERP_STORE_POS_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
class DepositConcurrencyTests(TransactionTestCase):
    """Run competing submissions through the real business and collection locks."""

    def test_two_tabs_cannot_deposit_or_reconcile_the_same_cash_twice(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        from django.contrib.messages.storage.fallback import FallbackStorage
        from django.db import connections
        from django.test import RequestFactory
        from apps.core.registry import synchronize

        synchronize(dry_run=False)
        owner = User.objects.create(username="owner", email="owner@example.org")
        business = BusinessEntity.objects.create(code="SHOP", business_name="Shop", primary_owner=owner)
        branch = Store.objects.create(business_entity=business, code="N", name="North")
        till = POSTerminal.objects.create(store=branch, code="01", name="Till")
        now = timezone.now()
        shift = CashierShift.objects.create(store=branch, terminal=till, cashier=owner, closed_by=owner,
                                            opening=100, counted=100, retained=20, active=None, closed_at=now)
        cash = CashCollection.objects.create(shift=shift, business=business, recipient=owner, expected=80,
                                             received=80, acknowledged_at=now)
        scope = Workspace(business.pk, None, "live")
        self.enterContext(patch.object(collections, "current_workspace", return_value=scope))
        self.enterContext(patch("apps.sales.drawers.module_status")).return_value.entitled = True

        def race(payload):
            start = Barrier(2, timeout=15)

            def submit(ref):
                try:
                    request = RequestFactory().post(reverse("sales:cash_deposits"), dict(
                        payload, revision=scope.revision, confirm="yes", reference=ref))
                    request.user = owner
                    request.session = {}
                    request._messages = FallbackStorage(request)
                    start.wait()
                    return deposits.index(request).status_code
                finally:
                    connections.close_all()

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sorted(pool.map(submit, ["REF1", "REF2"])), [302, 409])

        race(dict(action="deposit", collection=[cash.pk], amount="80", account="Bank",
                  deposited_on=timezone.localdate(now)))
        deposit = CashDeposit.objects.get()
        self.assertEqual(deposit.allocations.get().collection_id, cash.pk)
        race(dict(action="check", deposit=deposit.pk, latest=0, credited="80", posted_on=timezone.localdate(now)))
        self.assertEqual(deposit.checks.count(), 1)
        self.assertEqual(AuditLog.objects.filter(module="pos_deposits").count(), 2)
