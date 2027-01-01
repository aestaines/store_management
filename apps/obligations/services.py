"""Settlement transactions link the original obligation to one treasury movement."""
from decimal import Decimal
from uuid import UUID

from django.db import transaction
from django.db.models import F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.customers.models import Customer
from apps.purchases import services as purchases
from apps.purchases.models import PurchaseOrder, PurchasePayment
from apps.purchases.scope import PurchaseScope
from apps.purchases.selectors import MONEY, annotate_order_balance
from apps.sales.models import Sale, SaleInvoice
from apps.treasury import services as treasury
from apps.treasury.models import FundAccount, FundEntry
from .models import CustomerCollection, PayableTerm, Receivable, SupplierSettlement

Error = treasury.TreasuryError


def orders(actor, store):
    return PurchaseScope(actor, branch=store).orders().filter(
        status__in=[PurchaseOrder.Status.PARTIAL, PurchaseOrder.Status.RECEIVED])


def payable_rows(actor, store):
    return annotate_order_balance(orders(actor, store)).select_related("supplier", "payable_term")


def receivable_rows(store):
    return Receivable.objects.filter(store=store, customer__business_entity_id=store.business_entity_id).select_related(
        "customer").annotate(paid_sum=Coalesce(Sum("collections__fund_entry__amount", filter=Q(
            collections__fund_entry__store=store, collections__fund_entry__kind=FundEntry.Kind.CUSTOMER_RECEIPT,
            collections__fund_entry__destination__store=store)), Value(Decimal("0"), output_field=MONEY),
                                              output_field=MONEY)).annotate(order_due=F("amount") - F("paid_sum"))


def order_for(actor, store, pk):
    row = orders(actor, store).select_for_update().filter(pk=pk).first()
    if not row or row.received_total <= 0:
        raise Error("Choose a received purchase order in this branch.")
    return row


@transaction.atomic
def set_due(scope, actor, *, order, due_on):
    store = treasury.branch(scope)
    po = order_for(actor, store, order)
    if due_on < po.order_date:
        raise Error("Payment due date cannot precede the purchase order date.")
    previous = PayableTerm.objects.filter(order=po).first()
    old = str(previous.due_on) if previous else ""
    term, _ = PayableTerm.objects.update_or_create(order=po, defaults={"due_on": due_on, "actor": actor})
    audit.record(audit.Action.PURCHASE, "obligations", user=actor, instance=term,
                 old={"due_on": old}, new={"order": po.pk, "due_on": str(due_on)}, message="Supplier payment due date recorded")
    return term


METHODS = {
    FundAccount.Kind.CASH: {"cash"},
    FundAccount.Kind.PETTY: {"cash"},
    FundAccount.Kind.BANK: {"bank_transfer", "check"},
    FundAccount.Kind.WALLET: {"gcash", "maya"},
}


def match(entry, *, store, actor, kind, account, incoming, amount, ref, note):
    if (entry.store_id, entry.actor_id, entry.kind, entry.source_id, entry.destination_id,
            entry.amount, entry.reference, entry.note) != (store.pk, actor.pk, kind,
            None if incoming else account, account if incoming else None, amount, ref, note):
        raise Error("This transaction key was already used.")


@transaction.atomic
def settle(scope, actor, *, order, account, key, amount, method, reference, note=""):
    store = treasury.branch(scope)
    amount, ref = treasury.money(amount), treasury.reference(reference, 80)
    key = UUID(str(key))
    po = order_for(actor, store, order)
    existing = FundEntry.objects.filter(key=key).first()
    if existing:
        match(existing, store=store, actor=actor, kind=FundEntry.Kind.SUPPLIER_PAYMENT, account=account,
              incoming=False, amount=amount, ref=ref, note=note)
        settlement = SupplierSettlement.objects.filter(fund_entry=existing, payment__purchase_order=po,
                                                       payment__method=method).first()
        if not settlement:
            raise Error("This transaction key was already used.")
        return settlement
    source = treasury.account(store, account)
    if FundEntry.objects.filter(store=store, source=source, reference__iexact=ref).exists():
        raise Error("This debit reference is already in treasury.")
    if method not in METHODS.get(source.kind, ()):
        raise Error("The payment method must match the funding account type.")
    if PurchasePayment.objects.filter(supplier=po.supplier, reference__iexact=ref).exists():
        raise Error("This payment reference is already recorded for the supplier.")
    # The existing purchasing service locks the supplier and checks both order and supplier balances.
    try:
        payment = purchases.record_payment(supplier=po.supplier, purchase_order=po, branch=store,
            user=actor, amount=amount, method=method, reference=ref, paid_on=timezone.localdate(), note=note)
    except purchases.PurchaseError as exc:
        raise Error(str(exc)) from exc
    entry = treasury.record(store, actor, key=key, kind=FundEntry.Kind.SUPPLIER_PAYMENT, amount=amount,
                            source=source, ref=ref, note=note)
    return SupplierSettlement.objects.create(payment=payment, fund_entry=entry)


@transaction.atomic
def register(scope, actor, *, customer, reference, issued_on, due_on, amount, note):
    store = treasury.branch(scope)
    customer = Customer.objects.select_for_update().filter(pk=customer, business_entity_id=scope.business_id,
                                                            is_active=True).first()
    if not customer:
        raise Error("Select an active customer in this business.")
    ref = treasury.reference(reference, 100)
    note = treasury.reference(note, 255)
    amount = treasury.money(amount)
    if issued_on > timezone.localdate() or due_on < issued_on:
        raise Error("Check the issue date and agreed payment due date.")
    if (Sale.objects.filter(store__business_entity_id=scope.business_id, number__iexact=ref).exists()
            or SaleInvoice.objects.filter(business_entity_id=scope.business_id, number__iexact=ref).exists()):
        raise Error("This reference belongs to an existing ERP sale or invoice. Do not register it as external debt.")
    if Receivable.objects.filter(customer=customer, reference__iexact=ref).exists():
        raise Error("This customer document is already registered.")
    row = Receivable.objects.create(store=store, customer=customer, reference=ref, issued_on=issued_on,
                                    due_on=due_on, amount=amount, note=note, actor=actor)
    audit.record(audit.Action.CREATE, "obligations", user=actor, instance=row,
                 new={"customer": customer.pk, "amount": amount, "reference": ref}, message="Verified credit registered")
    return row


@transaction.atomic
def collect(scope, actor, *, receivable, account, key, amount, reference, note=""):
    store = treasury.branch(scope)
    amount, ref = treasury.money(amount), treasury.reference(reference, 80)
    key = UUID(str(key))
    row = Receivable.objects.select_for_update().filter(pk=receivable, store=store,
                                      customer__business_entity_id=scope.business_id).first()
    if not row:
        raise Error("Select a receivable in this branch.")
    existing = FundEntry.objects.filter(key=key).first()
    if existing:
        match(existing, store=store, actor=actor, kind=FundEntry.Kind.CUSTOMER_RECEIPT, account=account,
              incoming=True, amount=amount, ref=ref, note=note)
        collection = CustomerCollection.objects.filter(fund_entry=existing, receivable=row).first()
        if not collection:
            raise Error("This transaction key was already used.")
        return collection
    if CustomerCollection.objects.filter(receivable__customer=row.customer, fund_entry__reference__iexact=ref).exists():
        raise Error("This collection reference is already recorded for this customer.")
    if row.collections.exclude(fund_entry__store=store, fund_entry__kind=FundEntry.Kind.CUSTOMER_RECEIPT,
                               fund_entry__destination__store=store).exists():
        raise Error("Review the existing collection records before settling this document.")
    due = row.amount - (row.collections.aggregate(total=Sum("fund_entry__amount"))["total"] or Decimal("0"))
    if amount > due:
        raise Error("Collection exceeds the outstanding receivable.")
    destination = treasury.account(store, account)
    if FundEntry.objects.filter(store=store, destination=destination, reference__iexact=ref).exists():
        raise Error("This credit reference is already in treasury.")
    entry = treasury.record(store, actor, key=key, kind=FundEntry.Kind.CUSTOMER_RECEIPT, amount=amount,
                            destination=destination, ref=ref, note=note)
    return CustomerCollection.objects.create(receivable=row, fund_entry=entry)
