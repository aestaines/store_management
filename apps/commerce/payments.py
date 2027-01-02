"""Seller-configured payment choices, private proofs, and explicit settlement handoff.

The commerce order is not a financial ledger. Only existing POS/obligations
services create financial transactions.
"""
from collections import defaultdict
from decimal import Decimal
from uuid import uuid4
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.core import store_obligations
from apps.core.action_registry import OBLIGATIONS
from apps.core.entitlements import module_status
from apps.core.notices import notify_business
from apps.core.runtime_module_security import lock_runtime_modules
from apps.customers import credit, portal_uploads
from apps.customers.models import Customer, CustomerCreditPolicy, CustomerRelationship
from .models import OrderNotice, OrderRequest, PaymentArrangement, PaymentMethod, TransferProof, default_payment_channels

Method = PaymentMethod
State = PaymentArrangement.Status
DIGITAL = {Method.GCASH, Method.MAYA, Method.BANK}
AT_FULFILLMENT = {Method.CASH_PICKUP, Method.COD, Method.CARD_PICKUP}
RELEASED = {State.VERIFIED, State.COLLECTED, State.CREDIT_LINKED, State.NO_CHARGE}
META = {
    Method.CASH_PICKUP: ("fa-money-bill-wave", "Pay when you collect your order.", "pickup"),
    Method.COD: ("fa-truck", "Pay cash when your order arrives.", "delivery"),
    Method.GCASH: ("fa-mobile-screen-button", "Transfer after seller confirmation; upload proof.", ""),
    Method.MAYA: ("fa-wallet", "Transfer after seller confirmation; upload proof.", ""),
    Method.BANK: ("fa-building-columns", "Transfer after seller confirmation; upload proof.", ""),
    Method.CARD_PICKUP: ("fa-credit-card", "Pay using the seller's card terminal at pickup.", "pickup"),
    Method.CREDIT: ("fa-file-invoice-dollar", "Request payment terms on your approved customer account.", ""),
}


def channels(settings_row):
    # Never expose arbitrary JSON or disabled channel instructions.
    value = settings_row.payment_channels if settings_row else default_payment_channels()
    if not isinstance(value, dict):
        return {}
    return {key: value[key] for key in Method.values if key in value
            and isinstance(value[key], str) and len(value[key]) <= 500
            and (key not in DIGITAL or value[key].strip())}


def config_rows(settings_row):
    active = channels(settings_row)
    return [{"key": method, "label": label, "checked": method in active,
             "digital": method in DIGITAL, "instructions": active.get(method, "")}
            for method, label in Method.choices]


def parse_config(data):
    result = {}
    for method in Method.values:
        selected = data.get("pay_" + method, "")
        if selected not in ("", "on"):
            raise PermissionDenied
        instruction = data.get("instructions_" + method, "").strip() if method in DIGITAL else ""
        if len(instruction) > 500:
            raise ValidationError("Keep payment instructions within 500 characters.")
        if selected:
            if method in DIGITAL and not instruction:
                raise ValidationError(f"Enter the receiving account details for {Method(method).label}.")
            result[method] = instruction
    return result


def config_fields():
    return {"pay_" + key for key in Method.values} | {"instructions_" + key for key in DIGITAL}


def credit_ready(store):
    return bool(credit.enabled() and store_obligations.enabled()
                and store_obligations.synchronized("obligations.receivables")
                and module_status(business_id=store.business_entity_id, branch_id=store.pk, key=OBLIGATIONS).ready)


def eligible_credit(connection, branch):
    if not connection or not credit_ready(branch):
        return None
    return CustomerCreditPolicy.objects.filter(customer_id=connection.customer_id, customer__is_active=True,
        customer__business_entity_id=branch.business_entity_id, credit_enabled=True,
        credit_limit__gt=0, payment_terms_days__gt=0, currency_symbol=branch.currency_symbol).first()


def choices(settings_row, connection, branch):
    active = channels(settings_row)
    account = eligible_credit(connection, branch) if Method.CREDIT in active else None
    if not account:
        active.pop(Method.CREDIT, None)
    result = []
    for method, label in Method.choices:
        if method not in active:
            continue
        icon, description, fulfillment = META[method]
        if (fulfillment == "pickup" and not settings_row.pickup or
                fulfillment == "delivery" and not settings_row.delivery):
            continue
        if method == Method.CREDIT:
            description = f"Subject to your approved credit limit and {account.payment_terms_days}-day terms."
        result.append({"key": method, "label": label, "icon": icon, "description": description,
                       "fulfillment": fulfillment})
    return result


def match_fulfillment(method, fulfillment):
    return method in META and META[method][2] in ("", fulfillment)


def payable_amount(snapshots):
    return sum(((row["quantity"] * row["reference_price"]).quantize(Decimal("0.01")) for row in snapshots),
               Decimal("0.00"))


def check_credit(connection, branch, amount, *, exclude_order=None):
    """Recheck the approved relationship and live policy under the tenant lock.

    Unlinked online requests count against other online credit requests. The
    existing POS checkout still controls real exposure when the sale is posted.
    """
    lock_runtime_modules((OBLIGATIONS,))
    if not connection or not credit_ready(branch) or not amount > 0:
        raise ValidationError("Customer credit is not available for this order.")
    current = CustomerRelationship.objects.select_for_update().filter(pk=connection.pk, status="approved",
        business_id=branch.business_entity_id, customer__is_active=True,
        customer__business_entity_id=branch.business_entity_id, profile__user__is_active=True,
        profile__user__is_staff=False, profile__user__is_superuser=False).first()
    if not current or (exclude_order and (current.customer_id != exclude_order.customer_id
                                          or current.profile.user_id != exclude_order.buyer_id)):
        raise ValidationError("An active approved customer account is required.")
    customer = Customer.objects.select_for_update().get(pk=current.customer_id)
    account = eligible_credit(current, branch)
    if not account:
        raise ValidationError("Customer credit is not enabled for this account or currency.")
    outstanding_requests = PaymentArrangement.objects.filter(method=Method.CREDIT,
        order__customer_id=customer.pk, order__business_id=branch.business_entity_id,
        status__in=[State.CONFIRMATION, State.CREDIT_PENDING],
        order__status__in=["submitted", "review", "confirmed", "ready", "dispatched"])
    if exclude_order:
        outstanding_requests = outstanding_requests.exclude(order_id=exclude_order.pk)
    if outstanding_requests.exclude(order__currency=branch.currency_symbol).exists():
        raise ValidationError("Review the currency of the customer's other online credit requests.")
    pending = outstanding_requests.aggregate(total=Sum("amount"))["total"] or Decimal("0")
    try:
        credit.check_sale(customer, branch, amount + pending, credit.max_due(account))
    except credit.CreditError as exc:
        raise ValidationError(str(exc))
    return account


def create_arrangement(order, settings_row, connection, method, snapshots):
    if order.kind != OrderRequest.Kind.ORDER:
        return
    active = channels(settings_row)
    if method not in active or not match_fulfillment(method, order.method):
        raise ValidationError("Select a payment method offered for this fulfillment method.")
    amount = payable_amount(snapshots)
    if method == Method.CREDIT:
        check_credit(connection, order.branch, amount, exclude_order=order)
    PaymentArrangement.objects.create(order=order, method=method, amount=amount,
                                      instructions=active[method] if method in DIGITAL else "")


def arrangement_for(order, *, lock=False):
    rows = PaymentArrangement.objects.filter(order=order)
    if lock:
        rows = rows.select_for_update()
    return rows.first()


def event(order, status, occurrence=""):
    OrderNotice.objects.get_or_create(order=order, status=status, occurrence=str(occurrence))


def owner_only(actor, order):
    if actor.pk != order.business.primary_owner_id:
        raise PermissionDenied("Only the business owner can verify or record payments.")


def confirm(order, row):
    if row.status != State.CONFIRMATION:
        raise ValidationError("The payment arrangement is no longer awaiting confirmation.")
    # No silent payment destination or method changes after submission.
    from .policy import seller_settings
    active = seller_settings(order.storefront)
    if (not active or active.branch_id != order.branch_id or order.currency != order.branch.currency_symbol
            or row.method not in channels(active) or
            (row.method in DIGITAL and channels(active)[row.method] != row.instructions)):
        raise ValidationError("Payment settings or the storefront branch changed. Ask the buyer to submit a new order.")
    if row.method == Method.CREDIT:
        check_credit(order.relationship, order.branch, row.amount, exclude_order=order)
        row.status = State.CREDIT_PENDING
    elif row.amount == 0:
        row.status = State.NO_CHARGE
    else:
        row.status = State.DUE
    row.save(update_fields=["status", "updated_at"])


def guard_transition(order, operation):
    row = arrangement_for(order, lock=True)
    if not row:  # historical orders and RFQs have no payment arrangement
        return
    if operation == "confirm":
        confirm(order, row)
    elif operation in {"cancel", "reject"}:
        if row.status in {State.REVIEW, State.VERIFIED, State.COLLECTED, State.CREDIT_LINKED}:
            raise ValidationError("Resolve the submitted or recorded payment before cancelling. Refunds are not supported here.")
        row.status = State.CANCELLED
        row.save(update_fields=["status", "updated_at"])
    elif operation in {"ready", "dispatch"}:
        if row.method in DIGITAL | {Method.CREDIT} and row.status not in RELEASED:
            raise ValidationError("Verify the transfer or link the posted credit sale before releasing this order.")
    elif operation == "complete" and row.status not in RELEASED:
        raise ValidationError("Record the payment or link the posted credit sale before completing this order.")


def normalized_reference(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,79}", raw.strip(), re.ASCII):
        raise ValidationError("Enter a valid payment reference (letters, numbers, spaces, dot, dash or underscore).")
    # Consistent duplicate matching even when a reference has visual spaces.
    return "".join(raw.strip().upper().split())


def submit_proof(order, row, *, reference, upload, request):
    if (order.status != OrderRequest.Status.CONFIRMED or row.method not in DIGITAL
            or row.status not in {State.DUE, State.DECLINED}):
        raise ValidationError("Payment proof is not currently accepted for this order.")
    ref = normalized_reference(reference)
    if TransferProof.objects.filter(arrangement__order__business_id=order.business_id,
        arrangement__method=row.method, reference=ref, status="verified").exists():
        raise ValidationError("This transfer reference has already been verified.")
    data, extension = portal_uploads.validated(upload, allow_pdf=False)
    key = portal_uploads.save("order_payments", data, extension)
    try:
        proof = TransferProof.objects.create(arrangement=row, reference=ref, proof_key=key)
        row.status = State.REVIEW
        row.save(update_fields=["status", "updated_at"])
        event(order, "payment_review", proof.pk)
        audit.record(audit.Action.CREATE, "commerce", request=request, instance=proof,
                     new={"order": order.number, "status": proof.status}, message="Online payment proof submitted")
        notify_business(order.business, "commerce", "Payment proof awaiting verification", f"{order.number} · {order.branch_name}")
    except Exception:
        portal_uploads.storage().delete(key)
        raise
    return key


def verify_amount(raw, expected):
    if (not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,22}(?:\.[0-9]{1,2})?", raw, re.ASCII)
            or Decimal(raw) != expected or expected <= 0):
        raise ValidationError("Enter the full exact amount received for this order.")


def proof_decision(actor, order, row, data, request):
    if order.status != "confirmed" or row.method not in DIGITAL or row.status != State.REVIEW:
        raise ValidationError("There is no pending transfer to review.")
    attempt = data.get("attempt", "")
    if not attempt.isascii() or not attempt.isdecimal() or len(attempt) > 18:
        raise ValidationError("Reopen the current payment proof.")
    proof = row.proofs.select_for_update().filter(pk=int(attempt), status="review").first()
    if not proof:
        raise ValidationError("This payment proof has already changed.")
    note = data.get("note", "").strip()
    if data.get("operation") == "payment_verify":
        verify_amount(data.get("received_amount"), row.amount)
        if not portal_uploads.storage().exists(proof.proof_key):
            raise ValidationError("The payment proof is unavailable.")
        if TransferProof.objects.filter(arrangement__order__business_id=order.business_id,
            arrangement__method=row.method, reference=proof.reference, status="verified").exclude(pk=proof.pk).exists():
            raise ValidationError("This transfer reference was already verified on another order.")
        proof.status, row.status = "verified", State.VERIFIED
        event(order, "payment_verified", proof.pk)
    else:
        if not note:
            raise ValidationError("Enter a reason for declining this proof.")
        proof.status, row.status = "declined", State.DECLINED
        event(order, "payment_declined", proof.pk)
    proof.note, proof.reviewed_by, proof.reviewed_at = note, actor, timezone.now()
    proof.save(update_fields=["status", "note", "reviewed_by", "reviewed_at"])


def credit_record(actor, order, row, sale_number, scope):
    """Link, never create, the matching already posted POS credit sale."""
    from apps.obligations.models import Receivable
    from apps.sales.models import Sale
    lock_runtime_modules((OBLIGATIONS,))
    if (row.method != Method.CREDIT or row.status != State.CREDIT_PENDING or order.status != "confirmed"
            or not order.customer_id or not credit_ready(order.branch)
            or not store_obligations.allowed(actor, scope, "receivables")):
        raise ValidationError("A confirmed credit order and authorized receivables access are required.")
    if not sale_number or len(sale_number) > 24:
        raise ValidationError("Enter the POS sale number for this order.")
    receipt = (Receivable.objects.select_for_update().select_related("sale")
        .filter(store_id=order.branch_id, customer_id=order.customer_id, sale__number__iexact=sale_number,
                sale__status=Sale.Status.COMPLETED, sale__store_id=order.branch_id,
                sale__customer_id=order.customer_id, sale__created_at__gte=order.created_at,
                amount=row.amount, sale__total=row.amount).first())
    if (not receipt or order.currency != order.branch.currency_symbol or receipt.sale.payments.exists()
            or PaymentArrangement.objects.filter(credit_receivable=receipt).exists()):
        raise ValidationError("Choose an unused matching full-credit POS sale for this customer, branch and amount.")
    # Compare exact product/option/unit/price quantities, not only a coincidental total.
    ordered, sold = defaultdict(Decimal), defaultdict(Decimal)
    for line in order.lines.all():
        ordered[(line.variant_id, line.unit, line.menu_label, line.reference_price)] += line.quantity
    for line in receipt.sale.items.all():
        sold[(line.variant_id, line.unit, line.customization, line.unit_price)] += line.quantity
    if dict(ordered) != dict(sold):
        raise ValidationError("The POS sale products, options, units or prices do not match the order.")
    row.credit_receivable = receipt
    row.status = State.CREDIT_LINKED
    event(order, "credit_linked")


def seller_payment(actor, scope, order, data, request):
    owner_only(actor, order)
    row = arrangement_for(order, lock=True)
    if not row or data.get("expected_payment") != row.status or data.get("expected") != order.status:
        raise ValidationError("The order payment changed. Reopen it.")
    operation = data.get("operation")
    from . import driver_cash
    if operation == "payment_report_driver":
        driver_cash.report(order, row, actor, data, request, on_behalf=True)
        return
    if operation == "payment_remit":
        driver_cash.remit(order, row, actor, data, request)
    elif operation in {"payment_verify", "payment_decline"}:
        proof_decision(actor, order, row, data, request)
    elif operation == "payment_collect":
        if driver_cash.tracked(order, row):
            raise ValidationError("Use the driver cash report and remittance workflow for assigned COD orders.")
        if (row.method not in AT_FULFILLMENT or row.status != State.DUE or
                order.status != ("dispatched" if order.method == "delivery" else "ready")):
            raise ValidationError("Record payment only when the order is ready for pickup or out for delivery.")
        if data.get("actual_receipt") != "on":
            raise ValidationError("Confirm that the business actually received the payment.")
        if order.method == "delivery" and order.preparation and not order.handed_over_at:
            raise ValidationError("Confirm physical delivery before recording COD cash received.")
        verify_amount(data.get("received_amount"), row.amount)
        ref = data.get("collection_reference", "").strip()
        if row.method == Method.CARD_PICKUP or ref:
            ref = normalized_reference(ref)
        if ref and PaymentArrangement.objects.filter(order__business_id=order.business_id, method=row.method,
                collection_reference=ref, status=State.COLLECTED).exclude(pk=row.pk).exists():
            raise ValidationError("This collection reference has already been recorded.")
        row.collection_reference = ref
        row.status = State.COLLECTED
        event(order, "payment_collected")
    elif operation == "payment_link_credit":
        if order.fulfillment_warehouse_id:
            raise ValidationError("Post the reserved order directly through POS to create its credit sale.")
        credit_record(actor, order, row, data.get("collection_reference", "").strip(), scope)
    else:
        raise PermissionDenied
    row.reviewed_at, row.reviewed_by = timezone.now(), actor
    row.save()
    audit.record(audit.Action.UPDATE, "commerce", request=request, instance=row,
        new={"order": order.number, "status": row.status, "amount": str(row.amount)}, message="Online order payment reviewed")


def view_context(order, *, seller=False, owner=False):
    row = arrangement_for(order)
    if not row:
        return {}
    proofs = row.proofs.all() if not seller or owner else row.proofs.none()
    awaiting_transfer = order.status == "confirmed" and row.method in DIGITAL and row.status in {State.DUE, State.DECLINED}
    from .policy import seller_settings
    settings_row = seller_settings(order.storefront) if awaiting_transfer and not seller else None
    safe_destination = bool(settings_row and order.branch_id == settings_row.branch_id
                            and order.currency == order.branch.currency_symbol
                            and channels(settings_row).get(row.method) == row.instructions)
    blocked = set()
    if row.method in DIGITAL | {Method.CREDIT} and row.status not in RELEASED:
        blocked.update(("ready", "dispatch"))
    if row.status not in RELEASED or (order.fulfillment_warehouse_id and not order.sale_id):
        blocked.add("complete")
    if row.status in {State.REVIEW, State.VERIFIED, State.COLLECTED, State.CREDIT_LINKED}:
        blocked.update(("cancel", "reject"))
    from . import driver_cash
    tracked = driver_cash.tracked(order, row)
    collection = driver_cash.collection_for(order) if tracked else None
    outstanding = collection.outstanding if collection and seller else None
    custody_available = seller and owner and driver_cash.eligible(order, row)
    return {"arrangement": row, "proofs": proofs, "pending_proof": proofs.filter(status="review").first(),
        "driver_cash_tracked": tracked, "driver_cash_reported": bool(collection),
        "driver_cash_collection": collection if seller else None,
        "driver_cash_outstanding": outstanding,
        "can_report_driver_cash": bool(custody_available and not collection),
        "can_remit_driver_cash": bool(custody_available and collection and outstanding > 0),
        "remittance_key": uuid4() if custody_available and collection else None,
        "payment_blocked_operations": blocked,
        "show_instructions": bool(row.method in DIGITAL and ((seller and owner) or (awaiting_transfer and safe_destination))),
        "instructions_changed": not seller and awaiting_transfer and not safe_destination,
        "can_submit_proof": not seller and order.status == "confirmed" and row.method in DIGITAL and row.status in {State.DUE, State.DECLINED},
        "can_review_payment": seller and owner and row.status == State.REVIEW and order.status == "confirmed",
        "can_collect_payment": seller and owner and not tracked and row.method in AT_FULFILLMENT and row.status == State.DUE
                               and order.status == ("dispatched" if order.method == "delivery" else "ready")
                               and (order.method != "delivery" or not order.preparation or order.handed_over_at),
        "can_link_credit": seller and owner and not order.fulfillment_warehouse_id and row.status == State.CREDIT_PENDING and order.status == "confirmed",
        "is_payment_owner": owner, "is_seller": seller}
