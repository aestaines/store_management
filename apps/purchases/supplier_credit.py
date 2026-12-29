"""Post one original order line and lot at a time, using received quantities and values."""
from collections import defaultdict
from decimal import Decimal

from django import forms
from django.db import transaction

from apps.audit_logs import services as audit
from apps.inventory import services as stock
from apps.inventory.models import StockLevel, StockMovement
from .models import GoodsReceiptItem, PurchaseReturn, PurchaseReturnItem
from .services import PurchaseError, money


def returnable(po):
    receipts = po.receipts.filter(warehouse=po.warehouse)
    returns = po.returns.filter(supplier=po.supplier, warehouse=po.warehouse)
    if po.returns.exclude(supplier=po.supplier, warehouse=po.warehouse).exists():
        raise PurchaseError("Review the original supplier and location before returning goods.")
    ledger = StockMovement.objects.filter(warehouse=po.warehouse)
    incoming = ledger.filter(
        reference_type="receipt", movement_type=StockMovement.Type.PURCHASE_RECEIPT,
        reference_id__in=[str(pk) for pk in receipts.values_list("pk", flat=True)])
    outgoing = ledger.filter(reference_type="purchase_return", movement_type=StockMovement.Type.SUPPLIER_RETURN,
                             reference_id__in=[str(pk) for pk in returns.values_list("pk", flat=True)])
    remaining = defaultdict(Decimal)
    lots = {}
    for movement in (incoming | outgoing).select_related("batch"):
        key = (movement.variant_id, movement.batch_id)
        remaining[key] += movement.quantity
        lots[key] = movement.batch
    items = list(po.items.select_related("unit", "variant__product__base_unit"))
    returned = defaultdict(Decimal)
    for entry in PurchaseReturnItem.objects.filter(purchase_return__in=returns):
        returned[entry.variant_id] += entry.quantity
    factors = {}
    for delivery in GoodsReceiptItem.objects.filter(receipt__in=receipts, po_item__purchase_order=po):
        if delivery.quantity <= 0 or delivery.base_quantity <= 0:
            raise PurchaseError("Invalid received quantities.")
        factor = delivery.base_quantity / delivery.quantity
        if factors.setdefault(delivery.po_item_id, factor) != factor:
            raise PurchaseError("Review inconsistent purchase unit conversions before returning goods.")
    isolated = {(v, b): q for v, b, q in StockLevel.objects.filter(
        warehouse=po.warehouse, variant_id__in=[item.variant_id for item in items],
        quarantined__gt=0).values_list("variant_id", "batch_id", "quarantined")}
    rows = {}
    for item in items:
        left = item.received_quantity - returned[item.variant_id]
        if not left:
            continue
        factor = factors.get(item.pk)
        if not factor or left < 0:
            raise PurchaseError("Check the delivery history for this order.")
        accounted = Decimal("0")
        for (variant_id, batch_id), base in remaining.items():
            if variant_id != item.variant_id or not base:
                continue
            batch = lots[variant_id, batch_id]
            if base < 0 or (batch and batch.variant_id != variant_id):
                raise PurchaseError("Review the batch movement history before posting a credit.")
            quantity = stock.q3(base / factor)
            accounted += quantity
            rows[f"{item.pk}-{batch_id or 0}"] = dict(item=item, batch=batch, factor=factor,
                                                       quantity=quantity, base=base,
                                                       quarantined=isolated.get((variant_id, batch_id), 0))
        if accounted != left:
            raise PurchaseError("Received quantities and stock movements do not reconcile.")
    return rows


@transaction.atomic
def post_credit(po, rows, request):
    if not po.warehouse.is_active:
        raise PurchaseError("The receiving warehouse is inactive.")
    row = rows.get(request.POST.get("line"))
    reason = request.POST.get("reason", "").strip()
    if not row or not 0 < len(reason) <= 255:
        raise PurchaseError("Choose a received line and give a reason.")
    item = row["item"]
    try:
        qty = forms.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"),
                                 max_value=row["quantity"]).clean(request.POST.get("quantity"))
    except forms.ValidationError:
        raise PurchaseError("Check the quantity against the remaining delivery.")
    if not item.unit.allow_decimal and qty != int(qty):
        raise PurchaseError("This purchase unit cannot be split.")
    base = stock.q3(qty * row["factor"])
    if base <= 0 or base > row["base"] or (qty == row["quantity"] and base != row["base"]):
        raise PurchaseError("Check the quantity and purchase unit conversion.")
    # Spread actual receipt value, including tax and discounts, across remaining goods.
    # The final return takes the exact remaining cents. Payments do not reduce credit.
    weight = sum(r["quantity"] * r["item"].unit_cost for r in rows.values())
    outstanding = po.received_total - po.returned_total
    if outstanding < 0:
        raise PurchaseError("Credits already exceed receipts. Review this order.")
    credit = money(outstanding * qty * item.unit_cost / weight) if weight else Decimal("0.00")
    unit_cost = (credit / qty).quantize(Decimal("0.0001"))
    if unit_cost >= 10**10:
        raise PurchaseError("Credit per unit is outside the supported range.")
    ret = PurchaseReturn.objects.create(supplier=po.supplier, warehouse=po.warehouse, purchase_order=po,
                                        created_by=request.user, reason=reason, credit_amount=credit)
    ret.number = f"PRT-{ret.pk:06d}"
    ret.save(update_fields=["number"])
    PurchaseReturnItem.objects.create(purchase_return=ret, variant=item.variant, quantity=qty, unit=item.unit,
                                      base_quantity=base, unit_cost=unit_cost)
    quarantined = request.POST.get("source") == "quarantine"
    stock.post_movement(warehouse=po.warehouse, from_quarantine=quarantined, variant=item.variant, batch=row["batch"], quantity=-base,
                        movement_type=StockMovement.Type.SUPPLIER_RETURN, user=request.user,
                        unit_cost=item.variant.cost_price, reference_type="purchase_return",
                        reference_id=ret.pk, reference_label=ret.number, note=reason, allow_negative=False)
    if stock.available_for_sale(item.variant, po.warehouse) < 0:
        raise PurchaseError("This return would leave insufficient stock for existing reservations.")
    audit.record(audit.Action.PURCHASE, "purchases", request=request, instance=ret,
                 new={"order": po.number, "credit": credit, "quantity": qty, "quarantined": quarantined},
                 message=f"Supplier credit recorded for {po.number}")
    return ret
