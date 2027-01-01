"""Branch requests. The workspace guard authorizes the action before any writes."""
from uuid import UUID

from django import forms
from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.audit_logs import services as audit
from apps.catalog.business_scope import business_variants
from apps.catalog.models import ProductVariant
from . import services as stock
from .models import StockTransfer, StockTransferItem, StockMovement

STATES = {
    "pending": "Pending approval", "approved": "Approved", "in_transit": "In transit",
    "discrepancy": "Shortage reported", "short_closed": "Closed short",
    "completed": "Completed", "rejected": "Rejected",
}
ACTIVE = ("pending", "approved", "in_transit", "discrepancy")


def actions(transfer, workspace, actor):
    if not transfer.request_key:
        return ()
    if transfer.from_warehouse.store_id == workspace.branch_id:
        if transfer.status == "pending":
            return ("reject",) if transfer.created_by_id == actor.pk else ("approve", "reject")
        if transfer.status == "approved":
            return ("dispatch", "reject")
        if transfer.status == "discrepancy" and not transfer.events.filter(action="report", actor=actor).exists():
            return ("confirm",)
    if transfer.to_warehouse.store_id == workspace.branch_id:
        if transfer.status == "in_transit":
            return ("receive", "report")
        if transfer.status == "discrepancy":
            return ("receive",)
    return ()


def snapshot(item, qty):
    return {"sku": item.variant.sku, "quantity": str(qty), "unit": item.variant.product.base_unit.abbreviation,
            "batch": item.batch.batch_number if item.batch_id else ""}


def record(request, transfer, action, lines, note):
    event = transfer.events.create(actor=request.user, action=action, lines=lines, note=note)
    audit.record(audit.Action.INVENTORY, "inventory", request=request, user=request.user, instance=transfer,
                 new={"status": transfer.status, "event": event.pk, "action": action},
                 message=f"Transfer {transfer.number} · {action}")


@transaction.atomic
def submit(request, source, destination, lines, note):
    try:
        key = UUID(request.POST.get("request_key", ""))
    except ValueError:
        raise stock.StockError("Reopen the request form and try again.")
    if StockTransfer.objects.filter(request_key=key).exists():
        raise stock.StockError("This request was already submitted. Check transfer history.")
    if source.store_id == destination.store_id or not lines:
        raise stock.StockError("Choose another branch and add at least one product.")
    if len({v.pk for v, _ in lines}) != len(lines):
        raise stock.StockError("Combine duplicate SKUs into a single line.")
    transfer = StockTransfer.objects.create(request_key=key, from_warehouse=source, to_warehouse=destination,
                                            created_by=request.user, status="pending", note=note)
    transfer.number = f"TRF-{transfer.pk:06d}"
    transfer.save(update_fields=["number"])
    items = [transfer.items.create(variant=v, quantity=q) for v, q in lines]
    record(request, transfer, "request", [snapshot(i, i.quantity) for i in items], note)
    return transfer


def post(transfer, item, quantity, user, outgoing):
    stock.post_movement(
        warehouse=transfer.from_warehouse if outgoing else transfer.to_warehouse,
        variant=item.variant, batch=item.batch, quantity=-quantity if outgoing else quantity,
        movement_type=StockMovement.Type.TRANSFER_OUT if outgoing else StockMovement.Type.TRANSFER_IN,
        reference_type="transfer", reference_id=transfer.pk, reference_label=transfer.number,
        user=user, unit_cost=item.variant.cost_price, allow_negative=False if outgoing else None)


def dispatch(transfer, items, user):
    source = transfer.from_warehouse
    logs = []
    for item in items:
        variant = item.variant
        if not variant.is_active or not variant.product.is_active:
            raise stock.StockError("An item is inactive. Review this request before dispatch.")
        if item.quantity <= 0 or (not variant.product.base_unit.allow_decimal and item.quantity % 1):
            raise stock.StockError("Check the requested quantity against the current base unit.")
        if stock.available_for_sale(variant, source) < item.quantity:
            raise stock.StockError(f"Insufficient available stock for {variant.sku}. Check holds and expired lots.")
        for index, (batch, qty) in enumerate(stock.allocate(variant, source, item.quantity)):
            line = item if not index else StockTransferItem(transfer=transfer, variant=variant)
            line.batch, line.quantity = batch, qty
            line.save()
            post(transfer, line, qty, user, True)
            logs.append(snapshot(line, qty))
    transfer.status = "in_transit"
    return logs


def receive(request, transfer, items):
    logs = []
    allowed = {f"qty_{i.pk}" for i in items}
    if any(k.startswith("qty_") and k not in allowed for k in request.POST):
        raise PermissionDenied
    for item in items:
        raw = request.POST.get(f"qty_{item.pk}", "").strip()
        if not raw:
            continue
        try:
            qty = forms.DecimalField(max_digits=14, decimal_places=3, min_value=0).clean(raw)
        except forms.ValidationError:
            raise stock.StockError("Enter a valid quantity with up to three decimal places.")
        if not qty:
            continue
        if qty > item.remaining or (not item.variant.product.base_unit.allow_decimal and qty % 1):
            raise stock.StockError(f"Check the unit and remaining quantity for {item.variant.sku}.")
        post(transfer, item, qty, request.user, False)
        item.received += qty
        item.save(update_fields=["received"])
        logs.append(snapshot(item, qty))
    if not logs:
        raise stock.StockError("Enter the quantity received for at least one line.")
    if all(i.remaining == 0 for i in items):
        transfer.status = "completed"
    return logs


@transaction.atomic
def transition(request, transfer):
    workspace = request.inventory_overview_workspace
    action = request.POST.get("action")
    if action not in actions(transfer, workspace, request.user):
        raise PermissionDenied
    if request.POST.get("version") != str(transfer.events.order_by("-pk").values_list("pk", flat=True).first()):
        raise stock.StockError("This transfer changed. Review the latest quantities before continuing.")
    note = request.POST.get("note", "").strip()
    if len(note) > 255 or (action in ("reject", "report", "confirm") and not note):
        raise stock.StockError("Enter a reason of up to 255 characters.")
    items = list(transfer.items.select_for_update().select_related(
        "variant__product__base_unit", "batch").order_by("variant_id", "pk"))
    ids = {i.variant_id for i in items}
    if not ids or business_variants(ProductVariant.objects.filter(pk__in=ids), workspace.business_id).count() != len(ids):
        raise PermissionDenied
    logs = []
    if action == "dispatch":
        logs = dispatch(transfer, items, request.user)
    elif action == "receive":
        logs = receive(request, transfer, items)
    else:
        if action in ("report", "confirm"):
            logs = [snapshot(i, i.remaining) for i in items if i.remaining]
        transfer.status = {"approve": "approved", "reject": "rejected",
                           "report": "discrepancy", "confirm": "short_closed"}[action]
    transfer.save(update_fields=["status", "updated_at"])
    record(request, transfer, action, logs, note)
