"""All financial writes use row locks, branch checks and immutable reference records."""
from decimal import Decimal, InvalidOperation
from uuid import UUID

from django.db import transaction
from django.utils import timezone
from django.core.exceptions import PermissionDenied

from apps.audit_logs import services as audit
from apps.expenses.models import Expense, ExpenseCategory
from apps.sales.models import CashCollection, CashDeposit, DepositAllocation
from apps.stores.models import BusinessEntity, Store
from .models import ExpenseRequest, FundAccount, FundEntry, FundReconciliation


class TreasuryError(ValueError):
    pass


def money(value, *, allow_zero=False):
    try:
        amount = Decimal(str(value))
        if (not amount.is_finite() or amount != amount.quantize(Decimal("0.01"))
                or not (Decimal("0") if allow_zero else Decimal("0.01")) <= amount < Decimal("1000000000000")):
            raise TreasuryError("Enter a valid amount with at most two decimal places.")
        return amount
    except (InvalidOperation, TypeError):
        raise TreasuryError("Enter a valid amount.") from None


def reference(value, limit=160):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise TreasuryError("Enter a valid reference or explanation.")
    return value.strip()


def branch(scope):
    # Parent lock coordinates even concurrent operations on distinct accounts.
    return Store.objects.select_for_update().get(pk=scope.branch_id, business_entity_id=scope.business_id,
                                                  is_active=True, business_entity__is_active=True)


def account(store, pk):
    try:
        return FundAccount.objects.select_for_update().get(pk=pk, store=store, is_active=True)
    except (FundAccount.DoesNotExist, TypeError, ValueError):
        raise TreasuryError("Select an active funding account in this branch.") from None


def record(store, actor, *, key, kind, amount, source=None, destination=None, ref, note="", collection=None, deposit=None):
    key = UUID(str(key))
    amount = money(amount)
    ref = reference(ref)
    if len(note) > 255:
        raise TreasuryError("Remarks are too long.")
    # Branch lock held by every caller, then lock the involved accounts in ID order.
    ids = sorted({a.pk for a in (source, destination) if a})
    locked = {a.pk: a for a in FundAccount.objects.filter(store=store, pk__in=ids, is_active=True)
              .order_by("pk").select_for_update()}
    if len(locked) != len(ids):
        raise TreasuryError("Funding account is unavailable.")
    source = locked[source.pk] if source else None
    destination = locked[destination.pk] if destination else None
    existing = FundEntry.objects.filter(key=key).first()
    payload = (store.pk, actor.pk, kind, amount, getattr(source, "pk", None), getattr(destination, "pk", None),
               ref, note, getattr(collection, "pk", None), getattr(deposit, "pk", None))
    if existing:
        if (existing.store_id, existing.actor_id, existing.kind, existing.amount, existing.source_id,
                existing.destination_id, existing.reference, existing.note, existing.collection_id,
                existing.deposit_id) != payload:
            raise TreasuryError("This transaction reference was already used.")
        return existing
    if source and destination and source.pk == destination.pk:
        raise TreasuryError("Select different source and destination accounts.")
    if source and source.balance < amount:
        raise TreasuryError("Insufficient available funds.")
    if kind in {FundEntry.Kind.CAPITAL, FundEntry.Kind.LOAN, FundEntry.Kind.EXTERNAL} and (
            FundEntry.objects.filter(store=store, destination=destination, kind__in=[
                FundEntry.Kind.CAPITAL, FundEntry.Kind.LOAN, FundEntry.Kind.EXTERNAL, FundEntry.Kind.CUSTOMER_RECEIPT],
                reference__iexact=ref).exists()):
        raise TreasuryError("This external funding reference is already recorded for this account.")
    # Opening balance is one-time and must precede all ledger movements.
    if kind == FundEntry.Kind.OPENING and (destination.credits.exists() or destination.debits.exists()):
        raise TreasuryError("Opening balance can only be recorded for a new account.")
    return FundEntry.objects.create(key=key, store=store, actor=actor, kind=kind, amount=amount,
                                    source=source, destination=destination, reference=ref, note=note,
                                    collection=collection, deposit=deposit)


@transaction.atomic
def create_account(scope, actor, *, name, kind):
    store = branch(scope)
    name = reference(name, 100)
    if kind not in FundAccount.Kind.values:
        raise TreasuryError("Select a valid type.")
    if FundAccount.objects.filter(store=store, name__iexact=name).exists():
        raise TreasuryError("This account already exists.")
    row = FundAccount.objects.create(store=store, name=name, kind=kind)
    audit.record(audit.Action.CONFIG, "treasury", instance=row, user=actor, new={"store": store.pk, "name": name})
    return row


@transaction.atomic
def deactivate(scope, actor, *, pk):
    store = branch(scope)
    row = account(store, pk)
    if row.balance:
        raise TreasuryError("Transfer the remaining balance before deactivating this account.")
    row.is_active = False
    row.save(update_fields=["is_active", "updated_at"])
    return row


@transaction.atomic
def fund(scope, actor, *, pk, key, kind, amount, ref, note=""):
    store = branch(scope)
    if kind not in {"opening", "capital", "loan", "external"}:
        raise TreasuryError("Select a supported external funding source.")
    return record(store, actor, key=key, kind=kind, amount=amount, destination=account(store, pk), ref=ref, note=note)


@transaction.atomic
def transfer(scope, actor, *, source_id, destination_id, key, amount, ref, note=""):
    store = branch(scope)
    return record(store, actor, key=key, kind=FundEntry.Kind.TRANSFER, amount=amount,
                  source=account(store, source_id), destination=account(store, destination_id), ref=ref, note=note)


@transaction.atomic
def reconcile(scope, actor, *, pk, actual, ref, note=""):
    store = branch(scope)
    row = account(store, pk)
    actual = money(actual, allow_zero=True)
    expected = row.balance
    if actual != expected:
        reference(note, 255)
    return FundReconciliation.objects.create(account=row, actor=actor, expected=expected, actual=actual,
                                             reference=reference(ref), note=note)


@transaction.atomic
def import_collection(scope, actor, *, collection_id, account_id, key):
    store = branch(scope)
    row = account(store, account_id)
    if row.kind not in {FundAccount.Kind.CASH, FundAccount.Kind.PETTY}:
        raise TreasuryError("Physical collection requires a cash account.")
    from apps.sales.collections import business_rows
    collection = business_rows(store.business_entity).select_for_update().filter(
        pk=collection_id, shift__store=store).first()
    if not collection or not collection.acknowledged_at or collection.received is None:
        raise TreasuryError("Collection is unverified or unavailable.")
    if DepositAllocation.objects.filter(collection=collection, active=True).exists():
        raise TreasuryError("This collection has already been allocated to a deposit.")
    last = collection.reviews.filter(approved=True).order_by("-pk").first()
    amount = collection.received if collection.received == collection.expected else last.recount if last else None
    if not amount:
        raise TreasuryError("Resolve the collection count before importing.")
    previous = FundEntry.objects.filter(collection=collection).first()
    if previous and previous.key != UUID(str(key)):
        raise TreasuryError("This collection was already imported.")
    return record(store, actor, key=key, kind=FundEntry.Kind.COLLECTION, amount=amount,
                  destination=row, ref=f"Collection #{collection.pk}", collection=collection)


@transaction.atomic
def import_deposit(scope, actor, *, deposit_id, account_id, key):
    store = branch(scope)
    row = account(store, account_id)
    if row.kind != FundAccount.Kind.BANK:
        raise TreasuryError("Choose a bank fund account.")
    deposit = CashDeposit.objects.select_for_update().filter(pk=deposit_id, business_id=scope.business_id,
                                                            store=store, voided_at__isnull=True).first()
    if not deposit or not deposit.checks.filter(credited=deposit.amount).exists():
        raise TreasuryError("A matched bank deposit is required.")
    if deposit.bank_account_id and row.pk != deposit.bank_account_id:
        raise TreasuryError("Choose the registered destination bank account linked to this deposit.")
    if not deposit.bank_account_id and row.name.casefold() != deposit.account.strip().casefold():
        raise TreasuryError(
            f"Deposit #{deposit.pk} records bank account '{deposit.account}', but you selected "
            f"'{row.name}'. Verify the destination against the bank statement before importing."
        )
    previous = FundEntry.objects.filter(deposit=deposit).first()
    if previous and previous.key != UUID(str(key)):
        raise TreasuryError("This deposit was already imported.")
    return record(store, actor, key=key, kind=FundEntry.Kind.DEPOSIT, amount=deposit.amount,
                  destination=row, ref=f"Deposit #{deposit.pk}: {deposit.reference}"[:160], deposit=deposit)


@transaction.atomic
def request_expense(scope, actor, *, key, category_id, amount, payee, description):
    store = branch(scope)
    category = ExpenseCategory.objects.filter(pk=category_id, business_entity_id=scope.business_id, is_active=True).first()
    if not category:
        raise TreasuryError("Select an active expense category for this business.")
    key, amount, payee, description = UUID(str(key)), money(amount), reference(payee, 150), reference(description, 255)
    prior = ExpenseRequest.objects.filter(key=key).first()
    if prior:
        if (prior.store_id, prior.requested_by_id, prior.category_id, prior.amount, prior.payee, prior.description) != (
                store.pk, actor.pk, category.pk, amount, payee, description):
            raise TreasuryError("This expense request reference was already used.")
        return prior
    row = ExpenseRequest.objects.create(key=key, store=store, category=category, amount=amount,
                                        payee=payee, description=description, requested_by=actor)
    audit.record(audit.Action.CREATE, "treasury", user=actor, instance=row,
                 new={"status": row.status, "amount": amount, "category": category.pk},
                 message="Expense request submitted")
    return row


def expense_row(scope, pk):
    return ExpenseRequest.objects.select_for_update().filter(
        pk=pk, store_id=scope.branch_id, store__business_entity_id=scope.business_id,
        category__business_entity_id=scope.business_id).first()


def can_owner_self_approve(actor, business_id):
    """Only the current active primary owner, never platform staff or delegated administrators."""
    return bool(actor.is_authenticated and actor.is_active and not actor.is_staff and not actor.is_superuser
                and BusinessEntity.objects.filter(pk=business_id, is_active=True, primary_owner=actor).exists())


@transaction.atomic
def review(scope, actor, *, pk, approve, drawer_allowed=False, note=""):
    branch(scope)
    row = expense_row(scope, pk)
    if not row or row.status != ExpenseRequest.Status.PENDING:
        raise TreasuryError("The request is unavailable or already reviewed.")
    self_review = row.requested_by_id == actor.pk
    if self_review and (not approve or not can_owner_self_approve(actor, scope.business_id)):
        raise TreasuryError("Only the primary business owner may approve their own pending request. Other requesters need an independent reviewer.")
    if not approve:
        reference(note, 255)
    row.status = ExpenseRequest.Status.APPROVED if approve else ExpenseRequest.Status.REJECTED
    row.drawer_allowed = bool(approve and drawer_allowed)
    row.owner_self_approved = self_review
    row.reviewed_by, row.reviewed_at, row.review_note = actor, timezone.now(), note
    row.save(update_fields=["status", "drawer_allowed", "reviewed_by", "reviewed_at", "review_note",
                            "owner_self_approved", "updated_at"])
    audit.record(audit.Action.UPDATE, "treasury", user=actor, instance=row,
                 new={"status": row.status, "owner_self_approved": row.owner_self_approved,
                      "drawer_allowed": row.drawer_allowed, "note": note},
                 message="Primary owner approved own expense request" if self_review else "Expense request reviewed")
    return row


def post_expense(row, actor, *, fund_entry=None, drawer_event=None, receipt=None):
    if row.status != ExpenseRequest.Status.APPROVED or row.expense_id:
        raise TreasuryError("Expense is not approved or has already been paid.")
    expense = Expense(store=row.store, category=row.category, amount=row.amount,
                      expense_date=timezone.localdate(), payee=row.payee, description=row.description,
                      created_by=actor, receipt=receipt or "")
    expense.full_clean()
    expense.save()
    row.fund_entry, row.drawer_event, row.expense = fund_entry, drawer_event, expense
    row.status, row.paid_by, row.paid_at = ExpenseRequest.Status.PAID, actor, timezone.now()
    row.save(update_fields=["fund_entry", "drawer_event", "expense", "status", "paid_by", "paid_at", "updated_at"])
    return row


@transaction.atomic
def pay(scope, actor, *, pk, account_id, key, ref, receipt=None):
    store = branch(scope)
    row = expense_row(scope, pk)
    if not row or row.status != ExpenseRequest.Status.APPROVED:
        raise TreasuryError("The expense is unavailable or already paid.")
    entry = record(store, actor, key=key, kind=FundEntry.Kind.EXPENSE, amount=row.amount,
                   source=account(store, account_id), ref=reference(ref), note=f"Expense request #{row.pk}")
    return post_expense(row, actor, fund_entry=entry, receipt=receipt)


@transaction.atomic
def pay_drawer(scope, actor, *, pk, shift, key, amount):
    from apps.sales.models import ShiftEvent
    from apps.sales.shifts import reading, reconciling
    branch(scope)
    row = expense_row(scope, pk)
    if (not row or row.status != ExpenseRequest.Status.APPROVED or not row.drawer_allowed
            or row.amount != money(amount)):
        raise TreasuryError("Approved drawer expense unavailable or changed.")
    if (shift.store_id != scope.branch_id or shift.cashier_id != actor.pk or not shift.active
            or reconciling(shift) or money(amount) > Decimal(reading(shift)["Expected cash"])):
        raise TreasuryError("Insufficient cash or active drawer unavailable.")
    event = ShiftEvent.objects.create(shift=shift, actor=actor, operation="cash_out", amount=row.amount,
                                       key=key, note=f"Expense request #{row.pk}")
    post_expense(row, actor, drawer_event=event)
    return event
