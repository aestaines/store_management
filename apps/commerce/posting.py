"""Post a reserved online order through the authorized POS checkout.

The caller must hold the ordinary POS authorization transaction and own the
selected terminal. Only the owner with Commerce review may post these orders.
Prices, inventory demand, payment method, and customer are server snapshots.
"""
from decimal import Decimal
from uuid import UUID, uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Value
from django.db.models.functions import Replace, Upper
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.core import store_commerce, store_pos
from apps.core.action_registry import COMMERCE
from apps.core.runtime_module_security import lock_runtime_modules
from apps.customers import credit, portal_uploads
from apps.sales import services as pos
from apps.sales.models import Payment, PaymentProof, Sale
from . import capacity, payments, services

State = payments.State
Method = payments.Method


def get_order(request, reference, *, lock=False):
    scope = getattr(request, "shift_workspace", None)
    if not scope or not store_commerce.visible(request.user, scope, store_commerce.REVIEW):
        raise PermissionDenied
    if lock:
        lock_runtime_modules((COMMERCE,))
        if not store_commerce.visible(request.user, scope, store_commerce.REVIEW):
            raise PermissionDenied
    try:
        reference = UUID(str(reference))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("Invalid online order reference.")
    rows = services.seller_orders(scope)
    if lock:
        rows = rows.select_for_update()
    order = get_object_or_404(rows, reference=reference)
    payments.owner_only(request.user, order)
    if not store_pos.permitted(request.user, scope, (store_pos.OPEN, store_pos.CHECKOUT)):
        raise PermissionDenied
    return order


def payable(order, arrangement):
    if not order.fulfillment_warehouse_id or not arrangement or order.kind != "order":
        return False
    if order.preparation not in ("", "prepared"):
        return False
    if arrangement.status == State.CREDIT_PENDING and arrangement.method == Method.CREDIT:
        return order.status == "confirmed"
    if arrangement.status == State.VERIFIED and arrangement.method in payments.DIGITAL:
        return order.status in {"confirmed", "ready", "dispatched"}
    if arrangement.status == State.COLLECTED and arrangement.method in payments.AT_FULFILLMENT:
        return order.status == ("dispatched" if order.method == "delivery" else "ready")
    return False


def display(request, reference):
    order = get_order(request, reference)
    arrangement = payments.arrangement_for(order)
    if not arrangement or (not order.sale_id and not payable(order, arrangement)):
        raise ValidationError("Confirm the order and resolve its payment before posting to POS.")
    if not order.sale_id and arrangement.method == Method.CREDIT and not request.pos_can_credit:
        raise ValidationError("Enable POS customer credit permission and Accounts Receivable first.")
    return {
        "order": order, "arrangement": arrangement,
        "online_config": {"reference": str(order.reference), "credit": arrangement.method == Method.CREDIT,
                          "card": arrangement.method == Method.CARD_PICKUP,
                          "posted": bool(order.sale_id), "returnUrl": reverse("commerce:detail", args=[order.reference])},
    }


def post_order(request, store, warehouse, terminal, data, key):
    allowed = {"online_order", "key", "card_method", "credit_due_on", "drawer_session"}
    if set(data) - allowed:
        raise PermissionDenied
    proof_file = None
    try:
        with transaction.atomic():
            order = get_order(request, data["online_order"], lock=True)
            if order.branch_id != store.pk or order.fulfillment_warehouse_id != warehouse.pk or key != order.reference:
                raise ValidationError("Use the order's original sales location and checkout reference.")
            if order.sale_id:
                # Only the cashier who posted the original sale can use the regular checkout receipt response.
                if order.sale.cashier_id != request.user.pk:
                    raise ValidationError("This order was already posted. Open its sale from the order detail.")
                return order.sale, False
            arrangement = payments.arrangement_for(order, lock=True)
            if not payable(order, arrangement):
                raise ValidationError("The order payment or fulfillment status changed. Reopen the order.")
            if Sale.objects.filter(idempotency_key=key).exists():
                raise ValidationError("This checkout reference is already in use. Contact the business owner.")
            raw = capacity.order_lines(order)
            required = capacity.locked_demand(raw, warehouse)
            if capacity.held_demand(order) != required or capacity.reservation_rows(order).filter(expires_at__isnull=False).exists():
                raise ValidationError("The confirmed stock reservation no longer matches this order.")
            capacity.validate_demand(order, warehouse, required)
            if order.currency != store.currency_symbol or arrangement.amount <= 0:
                raise ValidationError("The order currency or amount is not supported.")
            lines = [dict(variant=line["variant"], quantity=line["quantity"], selection=line["menu_selection"] or None) for line in raw]
            agreed = {}
            for line, original in zip(lines, raw):
                identity, _, _ = pos.menu_selection(line["variant"].product, line["selection"])
                agreed[(line["variant"].pk, identity, None)] = original["reference_price"]
            # Use the immutable agreed product prices, never current promotions or client-supplied amounts.
            price_type = "wholesale" if all(line.price_kind == "trade" for line in order.lines.all()) else "retail"
            prepared, totals = pos.prepare_lines(store, lines, price_type, "", 0, order.customer,
                                                 agreed_prices=agreed)
            if totals["total"] != arrangement.amount:
                raise ValidationError("The agreed amount does not match current tax settings. Reconcile before posting.")
            payment_rows = []
            due = None
            if arrangement.method == Method.CREDIT:
                if "card_method" in data:
                    raise PermissionDenied
                if not getattr(request, "pos_credit_authorized", False) or not store_pos.credit_ready(request.shift_workspace):
                    raise PermissionDenied
                account = payments.check_credit(order.relationship, store, arrangement.amount, exclude_order=order)
                due = credit.max_due(account).isoformat()
                if data.get("credit_due_on") != "approved_terms":
                    raise ValidationError("Confirm the approved credit terms in POS.")
            else:
                if "credit_due_on" in data:
                    raise PermissionDenied
                method = "cash" if arrangement.method in {Method.COD, Method.CASH_PICKUP} else arrangement.method
                reference = arrangement.collection_reference
                if arrangement.method == Method.CARD_PICKUP:
                    method = data.get("card_method")
                    if method not in {"debit_card", "credit_card"}:
                        raise ValidationError("Choose the actual card transaction type.")
                elif "card_method" in data:
                    raise PermissionDenied
                if arrangement.method in payments.DIGITAL:
                    proof = arrangement.proofs.filter(status="verified").first()
                    if not proof or not proof.proof_key or not portal_uploads.storage().exists(proof.proof_key):
                        raise ValidationError("The verified online transfer evidence is unavailable.")
                    reference = proof.reference
                if len(reference) > 80:
                    raise ValidationError("The transaction reference exceeds the POS reference limit.")
                if reference and method != "cash":
                    duplicates = Payment.objects.filter(sale__store__business_entity_id=order.business_id,
                        method=method).annotate(normalized=Replace(Upper("reference"), Value(" "), Value("")))
                    if duplicates.filter(normalized=reference.replace(" ", "").upper()).exists():
                        raise ValidationError("This transaction reference is already posted in POS. Reconcile the sale first.")
                payment = dict(method=method, amount=str(arrangement.amount), reference=reference)
                if arrangement.method in payments.DIGITAL:
                    # Reuse independently verified buyer evidence via the normal POS proof validation.
                    proof_row = PaymentProof(store=store, uploaded_by=request.user, checkout_key=key,
                        payment_key=uuid4(), method=method, amount=arrangement.amount, reference=reference)
                    with portal_uploads.storage().open(proof.proof_key, "rb") as upload:
                        proof_row.image.save("online-" + uuid4().hex + ".webp", ContentFile(upload.read()), save=False)
                    proof_file = proof_row.image.name
                    proof_row.save()
                    payment["payment_key"] = str(proof_row.payment_key)
                payment_rows.append(payment)
            # Sale and reservation replacement are a single transaction. Failure rolls back release.
            capacity.release(order)
            sale, created = pos.checkout(user=request.user, store=store, warehouse=warehouse, lines=lines,
                payments=payment_rows, idempotency_key=key, customer=order.customer, price_type=price_type,
                request=request, terminal=terminal, terminal_session_key=request.session.session_key,
                terminal_token=request.session.get("pos_terminal_token"), credit_due_on=due, agreed_prices=agreed, already_prepared=order.preparation == "prepared")
            if not created or sale.total != arrangement.amount:
                raise ValidationError("The order sale could not be reconciled with the agreed amount.")
            order.sale = sale
            order.save(update_fields=["sale", "updated_at"])
            if arrangement.method in payments.DIGITAL:
                proof_row.status = PaymentProof.Status.VERIFIED
                proof_row.save(update_fields=["status", "updated_at"])
            if due:
                arrangement.credit_receivable = sale.credit_receivable
                arrangement.status = State.CREDIT_LINKED
                arrangement.reviewed_by = request.user
                arrangement.reviewed_at = timezone.now()
                arrangement.save()
                payments.event(order, "credit_linked")
            payments.event(order, "sale_posted")
            audit.record(audit.Action.UPDATE, "commerce", request=request, instance=order,
                         new={"sale": sale.number}, message="Reserved online order posted through POS")
            return sale, True
    except Exception:
        if proof_file:
            PaymentProof._meta.get_field("image").storage.delete(proof_file)
        raise
