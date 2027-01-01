from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.core.factories import make_store
from apps.expenses.models import Expense, ExpenseCategory
from apps.stores.models import BusinessEntity, POSTerminal
from apps.sales.models import CashierShift
from . import services as s
from .models import ExpenseRequest, FundEntry


class TreasuryTests(TestCase):
    def setUp(self):
        self.business = BusinessEntity.objects.create(code="TREAS", registered_name="Treasury")
        self.store, self.warehouse = make_store("TR", business_entity=self.business)
        self.other, _ = make_store("OTHER", business_entity=BusinessEntity.objects.create(code="OTHER", registered_name="Other"))
        self.scope = SimpleNamespace(business_id=self.business.pk, branch_id=self.store.pk)
        self.foreign = SimpleNamespace(business_id=self.other.business_entity_id, branch_id=self.other.pk)
        User = get_user_model()
        self.actor = User.objects.create_user(username="treasury-staff", email="treasury-staff@example.test")
        self.reviewer = User.objects.create_user(username="treasury-reviewer", email="treasury-reviewer@example.test")
        self.cash = s.create_account(self.scope, self.actor, name="Safe", kind="cash")
        self.petty = s.create_account(self.scope, self.actor, name="Petty cash", kind="petty")
        self.category = ExpenseCategory.objects.create(business_entity=self.business, name="Transport")

    def fund(self, amount="1000", **kwargs):
        return s.fund(self.scope, self.actor, pk=self.cash.pk, key=kwargs.pop("key", uuid4()),
                      kind=kwargs.pop("kind", "opening"), amount=amount, ref=kwargs.pop("ref", "Opening count"), **kwargs)

    def request(self, amount="200", **kwargs):
        return s.request_expense(self.scope, self.actor, key=uuid4(), category_id=self.category.pk,
                                 amount=amount, payee="Courier", description="Delivery", **kwargs)

    def test_transfer_and_idempotency(self):
        key = uuid4()
        self.assertEqual(self.fund(key=key).pk, self.fund(key=key).pk)
        with self.assertRaises(s.TreasuryError):
            self.fund("999", key=key)
        with self.assertRaises(s.TreasuryError):
            self.fund()
        s.transfer(self.scope, self.actor, source_id=self.cash.pk, destination_id=self.petty.pk,
                   key=uuid4(), amount="300", ref="Float")
        self.assertEqual(self.cash.balance, Decimal("700"))
        self.assertEqual(self.petty.balance, Decimal("300"))
        self.assertEqual(FundEntry.objects.count(), 2)
        with self.assertRaises(s.TreasuryError):
            s.transfer(self.scope, self.actor, source_id=self.cash.pk, destination_id=self.petty.pk,
                       key=uuid4(), amount="701", ref="Too much")
        self.assertEqual(self.cash.balance, Decimal("700"))

    def test_payment_once_independent_approval_and_no_unfunded_expense(self):
        row = self.request()
        with self.assertRaises(s.TreasuryError):
            s.review(self.scope, self.actor, pk=row.pk, approve=True)
        with self.assertRaises(s.TreasuryError):
            s.pay(self.scope, self.actor, pk=row.pk, account_id=self.cash.pk, key=uuid4(), ref="No approval")
        s.review(self.scope, self.reviewer, pk=row.pk, approve=True)
        with self.assertRaises(s.TreasuryError):
            s.pay(self.scope, self.actor, pk=row.pk, account_id=self.cash.pk, key=uuid4(), ref="No funds")
        self.assertFalse(Expense.objects.exists())
        self.fund()
        paid = s.pay(self.scope, self.actor, pk=row.pk, account_id=self.cash.pk, key=uuid4(), ref="Receipt 1")
        self.assertEqual(paid.status, ExpenseRequest.Status.PAID)
        self.assertEqual(paid.expense.funding_source, "Safe")
        self.assertEqual(paid.expense.payment_status, "Paid")
        self.assertEqual(self.cash.balance, Decimal("800"))
        with self.assertRaises(s.TreasuryError):
            s.pay(self.scope, self.actor, pk=row.pk, account_id=self.cash.pk, key=uuid4(), ref="Duplicate")
        self.assertEqual(Expense.objects.count(), 1)
        self.assertEqual(FundEntry.objects.count(), 2)

    def test_foreign_accounts_and_expenses_rejected(self):
        account = s.create_account(self.foreign, self.actor, name="Foreign", kind="cash")
        self.fund()
        with self.assertRaises(s.TreasuryError):
            s.transfer(self.scope, self.actor, source_id=self.cash.pk, destination_id=account.pk,
                       key=uuid4(), amount="100", ref="Wrong branch")
        row = self.request()
        with self.assertRaises(s.TreasuryError):
            s.review(self.foreign, self.reviewer, pk=row.pk, approve=True)
        self.assertEqual(account.balance, 0)
        self.assertEqual(self.cash.balance, Decimal("1000"))

    def test_reconciliation_does_not_change_balance(self):
        self.fund()
        with self.assertRaises(s.TreasuryError):
            s.reconcile(self.scope, self.actor, pk=self.cash.pk, actual="990", ref="Count")
        count = s.reconcile(self.scope, self.actor, pk=self.cash.pk, actual="990", ref="Count", note="Short")
        self.assertEqual(count.difference, Decimal("-10"))
        self.assertEqual(self.cash.balance, Decimal("1000"))
        with self.assertRaises(s.TreasuryError):
            s.deactivate(self.scope, self.actor, pk=self.cash.pk)

    def test_rejected_request_cannot_be_paid(self):
        row = self.request()
        s.review(self.scope, self.reviewer, pk=row.pk, approve=False, note="Not authorized")
        self.fund()
        with self.assertRaises(s.TreasuryError):
            s.pay(self.scope, self.actor, pk=row.pk, account_id=self.cash.pk, key=uuid4(), ref="Denied")
        self.assertFalse(Expense.objects.exists())

    def test_drawer_payment_is_a_single_cash_out(self):
        from apps.sales.shifts import reading
        from apps.sales.models import ShiftEvent
        terminal = POSTerminal.objects.create(store=self.store, code="01", name="Till")
        shift = CashierShift.objects.create(store=self.store, terminal=terminal, cashier=self.actor, opening=Decimal("300"))
        row = self.request()
        s.review(self.scope, self.reviewer, pk=row.pk, approve=True, drawer_allowed=True)
        with self.assertRaises(s.TreasuryError):
            s.pay_drawer(self.scope, self.actor, pk=row.pk, shift=shift, key=uuid4(), amount="201")
        event = s.pay_drawer(self.scope, self.actor, pk=row.pk, shift=shift, key=uuid4(), amount="200")
        self.assertEqual(Decimal(reading(shift)["Expected cash"]), Decimal("100"))
        row.refresh_from_db()
        self.assertEqual(row.drawer_event, event)
        self.assertEqual(row.expense.funding_source, "POS · 01")
        self.assertEqual(row.expense.payment_status, "Paid")
        self.assertEqual(FundEntry.objects.count(), 0)
        with self.assertRaises(s.TreasuryError):
            s.pay_drawer(self.scope, self.actor, pk=row.pk, shift=shift, key=uuid4(), amount="200")
        self.assertEqual(ShiftEvent.objects.count(), 1)

    def test_verified_collection_import_cannot_be_deposited_again(self):
        from django.utils import timezone
        from apps.sales.models import CashCollection
        from apps.sales.deposits import available
        terminal = POSTerminal.objects.create(store=self.store, code="01", name="Till")
        shift = CashierShift.objects.create(store=self.store, terminal=terminal, cashier=self.actor, opening=Decimal("300"))
        shift.closed_at, shift.active = timezone.now(), None
        shift.save(update_fields=["closed_at", "active"])
        collection = CashCollection.objects.create(shift=shift, business=self.business, recipient=self.actor,
                                                    expected=Decimal("300"))
        with self.assertRaises(s.TreasuryError):
            s.import_collection(self.scope, self.actor, collection_id=collection.pk, account_id=self.cash.pk, key=uuid4())
        collection.received = Decimal("300")
        collection.acknowledged_at = timezone.now()
        collection.save()
        self.assertTrue(available(self.business).filter(pk=collection.pk).exists())
        key = uuid4()
        entry = s.import_collection(self.scope, self.actor, collection_id=collection.pk, account_id=self.cash.pk, key=key)
        self.assertEqual(s.import_collection(self.scope, self.actor, collection_id=collection.pk, account_id=self.cash.pk, key=key), entry)
        self.assertFalse(available(self.business).filter(pk=collection.pk).exists())
        with self.assertRaises(s.TreasuryError):
            s.import_collection(self.scope, self.actor, collection_id=collection.pk, account_id=self.petty.pk, key=uuid4())
        self.assertEqual(self.cash.balance, Decimal("300"))

    def test_matched_deposits_and_collection_are_not_double_credited(self):
        from django.utils import timezone
        from apps.sales.models import CashCollection, CashDeposit, DepositAllocation, StatementCheck
        bank = s.create_account(self.scope, self.actor, name="Business Bank", kind="bank")
        terminal = POSTerminal.objects.create(store=self.store, code="01", name="Till")
        shift = CashierShift.objects.create(store=self.store, terminal=terminal, cashier=self.actor,
                                             opening=Decimal("300"), active=None, closed_at=timezone.now())
        collection = CashCollection.objects.create(shift=shift, business=self.business, recipient=self.actor,
                                                    expected=Decimal("300"), received=Decimal("300"),
                                                    acknowledged_at=timezone.now())
        deposit = CashDeposit.objects.create(business=self.business, store=self.store, recorded_by=self.actor,
                                              deposited_on=timezone.localdate(), account=bank.name,
                                              reference="BANK-005", amount=300)
        DepositAllocation.objects.create(deposit=deposit, collection=collection, amount=300)
        with self.assertRaises(s.TreasuryError):
            s.import_collection(self.scope, self.actor, collection_id=collection.pk, account_id=self.cash.pk, key=uuid4())
        with self.assertRaises(s.TreasuryError):
            s.import_deposit(self.scope, self.actor, deposit_id=deposit.pk, account_id=bank.pk, key=uuid4())
        StatementCheck.objects.create(deposit=deposit, checked_by=self.reviewer, posted_on=timezone.localdate(),
                                       reference="BANK-STATEMENT", credited=300)
        key = uuid4()
        first = s.import_deposit(self.scope, self.actor, deposit_id=deposit.pk, account_id=bank.pk, key=key)
        self.assertEqual(s.import_deposit(self.scope, self.actor, deposit_id=deposit.pk, account_id=bank.pk, key=key), first)
        with self.assertRaises(s.TreasuryError):
            s.import_deposit(self.scope, self.actor, deposit_id=deposit.pk, account_id=bank.pk, key=uuid4())
        self.assertEqual(bank.balance, Decimal("300"))
        self.assertEqual(self.cash.balance, 0)

    def test_primary_owner_self_approval_audited_and_payment_separate(self):
        from django.db import IntegrityError, transaction
        from django.utils import timezone

        self.business.primary_owner = self.actor
        self.business.save(update_fields=["primary_owner"])
        self.fund()
        row = self.request()
        approved = s.review(self.scope, self.actor, pk=row.pk, approve=True, note="Monthly utility")
        self.assertTrue(approved.owner_self_approved)
        self.assertEqual(approved.reviewed_by_id, self.actor.pk)
        self.assertEqual(self.cash.balance, Decimal("1000"))
        self.assertFalse(Expense.objects.exists())
        self.business.primary_owner = self.reviewer
        self.business.save(update_fields=["primary_owner"])
        other = self.request()
        with self.assertRaises(s.TreasuryError):
            s.review(self.scope, self.actor, pk=other.pk, approve=True)
        # The prior decision remains valid history after a change of owner.
        paid = s.pay(self.scope, self.reviewer, pk=row.pk, account_id=self.cash.pk,
                     key=uuid4(), ref="Utility receipt")
        self.assertTrue(paid.owner_self_approved)
        self.assertEqual(self.cash.balance, Decimal("800"))
        self.assertEqual(Expense.objects.count(), 1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ExpenseRequest.objects.filter(pk=other.pk).update(
                status="approved", reviewed_by=self.actor, reviewed_at=timezone.now())
        with self.assertRaises(IntegrityError), transaction.atomic():
            ExpenseRequest.objects.filter(pk=other.pk).update(
                status="approved", reviewed_by=self.reviewer, reviewed_at=timezone.now(), owner_self_approved=True)
