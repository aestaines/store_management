"""Driver custody subledger. No POS, account balance, or treasury journal writes.

All mutations run in an authorized runtime transaction with the OrderRequest
row locked, followed by its PaymentArrangement and custody row in that order.
"""
from decimal import Decimal
import re
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import DecimalField, Sum, Value
from django.db.models.functions import Coalesce

from apps.audit_logs import services as audit
from .models import DriverCashCollection, DriverCashRemittance
from . import payments


def tracked(order, arrangement):
    return bool(arrangement and arrangement.method == payments.Method.COD
                and order.method == "delivery" and order.driver_id)


def collection_for(order, *, lock=False):
    rows = DriverCashCollection.objects.filter(order=order)
    if lock:
        rows = rows.select_for_update()
    return rows.first()


def eligible(order, arrangement):
    return bool(tracked(order, arrangement) and order.status == "dispatched"
                and order.handed_over_at and not order.sale_id
                and arrangement.status == payments.State.DUE)


def positive_amount(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,22}(?:\.[0-9]{1,2})?", raw, re.ASCII):
        raise ValidationError("Enter a positive cash amount to two decimal places.")
    amount = Decimal(raw)
    if amount <= 0:
        raise ValidationError("Enter a positive cash amount.")
    return amount


def report(order, arrangement, actor, data, request, *, on_behalf=False):
    # Driver self-report is distinct from the owner's evidence-backed recovery.
    if on_behalf:
        payments.owner_only(actor, order)
    elif actor.pk != order.driver_id:
        raise PermissionDenied
    if not eligible(order, arrangement):
        raise ValidationError("Report COD only for an assigned, delivered, unpaid order.")
    if data.get("actual_receipt") != "on":
        raise ValidationError("Confirm that the assigned driver actually collected the cash.")
    payments.verify_amount(data.get("received_amount"), arrangement.amount)
    from .documents import collection_reference
    raw_reference = data.get("collection_reference", "")
    if isinstance(raw_reference, str) and not raw_reference.strip():
        raw_reference = collection_reference(order)
    reference = payments.normalized_reference(raw_reference)
    previous = collection_for(order, lock=True)
    if previous:
        if (previous.driver_id == order.driver_id and previous.amount == arrangement.amount
                and previous.reference == reference and previous.reported_by_id == actor.pk):
            return previous
        raise ValidationError("A driver cash report already exists; do not report it twice.")
    row = DriverCashCollection.objects.create(order=order, driver_id=order.driver_id,
        reported_by=actor, amount=arrangement.amount, reference=reference)
    payments.event(order, "cod_reported")
    audit.record(audit.Action.CREATE, "commerce", request=request, user=actor, instance=row,
        new={"order": order.number, "driver": row.driver_id, "amount": str(row.amount)},
        message="Actual COD cash reported in driver custody; business receipt still unverified")
    return row


def remit(order, arrangement, actor, data, request, *, authorized_dispatcher=False):
    # Owner may test a one-person business; all other receivers need the
    # branch Delivery Management manage grant and cannot verify their own cash.
    if actor.pk != order.business.primary_owner_id:
        if not authorized_dispatcher or actor.pk == order.driver_id:
            raise PermissionDenied
    if not eligible(order, arrangement):
        raise ValidationError("This COD order is no longer awaiting driver remittance.")
    if data.get("actual_receipt") != "on":
        raise ValidationError("Confirm that the business physically received the stated cash.")
    row = collection_for(order, lock=True)
    if not row or row.driver_id != order.driver_id or row.amount != arrangement.amount:
        raise ValidationError("Record the assigned driver's actual collection first.")
    amount = positive_amount(data.get("received_amount"))
    reference = payments.normalized_reference(data.get("collection_reference", ""))
    try:
        key = UUID(str(data.get("remittance_key")))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("Reopen the order to obtain a valid receipt reference.") from None
    existing = DriverCashRemittance.objects.filter(key=key).first()
    if existing:
        if (existing.collection_id, existing.amount, existing.reference, existing.received_by_id) == (
                row.pk, amount, reference, actor.pk):
            return
        raise ValidationError("This remittance key was already used.")
    if row.remittances.filter(reference=reference).exists():
        raise ValidationError("This receipt reference is already recorded for the order.")
    outstanding = row.outstanding
    if amount > outstanding:
        raise ValidationError("Remittance exceeds the driver's outstanding cash.")
    try:
        with transaction.atomic():
            receipt = DriverCashRemittance.objects.create(collection=row, key=key, amount=amount,
                reference=reference, received_by=actor)
    except IntegrityError:
        # A globally duplicated receipt key can race across different tenants.
        raise ValidationError("The receipt reference was already used. Reopen the order.") from None
    if amount == outstanding:
        arrangement.status = payments.State.COLLECTED
        arrangement.collection_reference = "COD-" + order.reference.hex.upper()
        payments.event(order, "payment_collected")
    audit.record(audit.Action.CREATE, "commerce", request=request, user=actor, instance=receipt,
        new={"order": order.number, "received": str(amount), "outstanding": str(outstanding - amount)},
        message="Driver cash physically received; pending normal POS posting and Treasury collection")


def treasury_rows(scope):
    return DriverCashCollection.objects.filter(order__business_id=scope.business_id,
        order__branch_id=scope.branch_id, order__branch__business_entity_id=scope.business_id,
        order__storefront__business_id=scope.business_id).select_related("driver", "order").annotate(
        received_total=Coalesce(Sum("remittances__amount"), Value(Decimal("0.00")),
                               output_field=DecimalField(max_digits=24, decimal_places=2))).order_by("-order__created_at", "-pk")


def treasury_summary(scope):
    # Amounts already posted in POS must not be counted as cash pending POS.
    # Separate currencies rather than silently adding unlike currencies.
    rows = DriverCashCollection.objects.filter(order__business_id=scope.business_id,
        order__branch_id=scope.branch_id, order__branch__business_entity_id=scope.business_id,
        order__storefront__business_id=scope.business_id, order__sale__isnull=True)
    reports = rows.order_by().values("order__currency").annotate(total=Sum("amount"))
    remits = DriverCashRemittance.objects.filter(collection__in=rows).order_by().values(
        "collection__order__currency").annotate(total=Sum("amount"))
    received = {r["collection__order__currency"]: r["total"] for r in remits}
    return [{"currency": r["order__currency"], "outstanding": r["total"] - received.get(r["order__currency"], Decimal("0.00")),
             "pending_pos": received.get(r["order__currency"], Decimal("0.00"))} for r in reports]


def delivery_summary(scope, driver_id=None):
    """Branch-scoped unposted driver cash, grouped by driver and currency."""
    from .services import seller_orders
    rows = DriverCashCollection.objects.filter(order__in=seller_orders(scope).filter(sale__isnull=True))
    if driver_id is not None:
        rows = rows.filter(driver_id=driver_id)
    reports = rows.order_by().values("driver_id", "driver__first_name", "driver__last_name",
                                    "driver__username", "order__currency").annotate(total=Sum("amount"))
    remits = DriverCashRemittance.objects.filter(collection__in=rows).order_by().values(
        "collection__driver_id", "collection__order__currency").annotate(total=Sum("amount"))
    received = {(r["collection__driver_id"], r["collection__order__currency"]): r["total"] for r in remits}
    return [{"driver": (" ".join((r["driver__first_name"], r["driver__last_name"])).strip()
                         or r["driver__username"]), "currency": r["order__currency"],
             "reported": r["total"], "received": received.get((r["driver_id"], r["order__currency"]), Decimal("0.00")),
             "outstanding": r["total"] - received.get((r["driver_id"], r["order__currency"]), Decimal("0.00"))}
            for r in reports]
