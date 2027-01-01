"""Purchasing workflow: draft -> pending -> approved -> (partially) received, plus payments and returns."""
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.catalog.services import ConversionError, to_base_quantity
from apps.inventory import services as stock
from apps.inventory.models import StockMovement
from apps.inventory.services import StockError, q3

from .scope import PurchaseScope
from .models import (GoodsReceipt, GoodsReceiptItem, PurchaseOrder, PurchaseOrderItem, PurchasePayment, PurchaseReturn,
                     PurchaseReturnItem)

Status = PurchaseOrder.Status
Action = audit.Action
CENT = Decimal("0.01")


class PurchaseError(Exception):
    """A purchasing action that is not allowed (shown to the user)."""


def _locked(queryset, obj):
    current = queryset.select_for_update().filter(pk=obj.pk).first()
    if current is None:
        raise PurchaseError("This record is unavailable for the current business or branch.")
    return current


def _purchase_inputs(access, supplier, warehouse, lines):
    supplier = _locked(access.suppliers, supplier)
    warehouse = _locked(access.warehouses.filter(is_active=True, store__is_active=True), warehouse)
    ids = {line["variant"].pk for line in lines}
    variants = access.variants.select_for_update().select_related(
        "product", "product__base_unit", "product__purchase_unit",
    ).in_bulk(ids)
    if len(variants) != len(ids):
        raise PurchaseError("A product is unavailable for the current business.")
    return supplier, warehouse, variants


def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _base(variant, quantity, unit):
    try:
        return q3(to_base_quantity(variant.product, quantity, unit))
    except ConversionError as exc:
        raise PurchaseError(str(exc))


def _check_quantity(variant, unit, quantity):
    if quantity <= 0:
        raise PurchaseError(f"Quantity for {variant.display_name} must be greater than zero.")
    if not unit.allow_decimal and quantity != quantity.to_integral_value():
        raise PurchaseError(f"{variant.display_name} is bought in {unit.name}, which cannot be split.")


def recalculate(po):
    items = list(po.items.all())
    subtotal = sum((i.line_total for i in items), Decimal("0"))
    if po.discount_amount > subtotal:
        raise PurchaseError("The discount cannot be more than the order subtotal.")
    po.subtotal = money(subtotal)
    po.tax_amount = money((po.subtotal - po.discount_amount) * po.tax_rate / 100)
    po.total = po.subtotal - po.discount_amount + po.tax_amount


# ------------------------------------------------------------------ create / edit
def save_order(*, po=None, user, supplier, warehouse, order_date, expected_date, discount_amount, tax_rate, notes, lines,
               request=None, branch=None):
    """Create a draft or replace the lines of an existing draft. `lines`: dicts of variant, quantity, unit_cost."""
    if not lines:
        raise PurchaseError("Add at least one product to the order.")
    with transaction.atomic():
        access = PurchaseScope(user, branch=branch)
        supplier, warehouse, variants = _purchase_inputs(access, supplier, warehouse, lines)
        if branch is not None and (not supplier.is_active or any(
                not v.is_active or not v.product.is_active for v in variants.values())):
            raise PurchaseError("Only active suppliers and products are available.")
        if po is None:
            po = PurchaseOrder(created_by=user)
        else:
            po = _locked(access.orders(), po)
            if po.status != Status.DRAFT:
                raise PurchaseError("Only draft orders can be edited.")
            po.items.all().delete()
        po.supplier, po.warehouse = supplier, warehouse
        po.order_date, po.expected_date = order_date, expected_date
        po.discount_amount, po.tax_rate, po.notes = Decimal(discount_amount or 0), Decimal(tax_rate or 0), notes[:255]
        po.save()
        if not po.number:
            po.number = f"PO-{po.pk:06d}"
        seen = set()
        for line in lines:
            variant = variants[line["variant"].pk]
            if variant.pk in seen:
                raise PurchaseError(f"{variant.display_name} is listed twice. Combine the quantities on one line.")
            seen.add(variant.pk)
            unit = variant.product.unit_for_purchase
            qty, cost = Decimal(line["quantity"]), Decimal(line["unit_cost"])
            _check_quantity(variant, unit, qty)
            if cost < 0:
                raise PurchaseError("Costs cannot be negative.")
            _base(variant, qty, unit)  # fail early if the unit cannot be converted
            PurchaseOrderItem.objects.create(purchase_order=po, variant=variant, unit=unit, quantity=qty, unit_cost=cost)
        recalculate(po)
        if branch is not None and max(po.total, po.subtotal, po.tax_amount) >= 10**12:
            raise PurchaseError("Order total exceeds the supported amount.")
        po.save()
        audit.record(Action.PURCHASE, "purchases", request=request, user=user, instance=po,
                     new={"supplier": str(supplier), "total": po.total, "status": po.status},
                     message=f"Purchase order {po.number} saved as draft")
    return po


# ------------------------------------------------------------------ status changes
def _change_status(po, allowed_from, new_status, user, message, request=None, *, branch=None, **extra):
    with transaction.atomic():
        po = _locked(PurchaseScope(user, branch=branch).orders(), po)
        if po.status not in allowed_from:
            raise PurchaseError(f"This order is {po.get_status_display().lower()}, so that action is not available.")
        old = po.status
        po.status = new_status
        for k, v in extra.items():
            setattr(po, k, v)
        po.save()
        audit.record(Action.PURCHASE, "purchases", request=request, user=user, instance=po,
                     old={"status": old}, new={"status": new_status}, message=message)
    return po


def submit(po, user, request=None, *, branch=None):
    if not po.items.exists():
        raise PurchaseError("Add products before submitting.")
    return _change_status(po, (Status.DRAFT,), Status.PENDING, user, f"{po.number} submitted for approval", request, branch=branch)


def approve(po, user, request=None, *, branch=None):
    return _change_status(po, (Status.PENDING,), Status.APPROVED, user, f"{po.number} approved", request, branch=branch,
                          approved_by=user, approved_at=timezone.now())


def return_to_draft(po, user, request=None, *, branch=None):
    return _change_status(po, (Status.PENDING, Status.APPROVED), Status.DRAFT, user, f"{po.number} returned to draft", request,
                          branch=branch, approved_by=None, approved_at=None)


def cancel(po, user, request=None, *, branch=None):
    if po.receipts.exists():
        raise PurchaseError("Goods have already been received on this order, so it cannot be cancelled.")
    return _change_status(po, (Status.DRAFT, Status.PENDING, Status.APPROVED), Status.CANCELLED, user,
                          f"{po.number} cancelled", request, branch=branch)


# ------------------------------------------------------------------ receiving
def receive(po, user, lines, note="", request=None, *, branch=None):
    """Receive goods. `lines`: dicts of item (PurchaseOrderItem), quantity, batch_number, expiry_date."""
    with transaction.atomic():
        access = PurchaseScope(user, branch=branch)
        po = _locked(access.orders().select_related("supplier", "warehouse", "warehouse__store"), po)
        if po.status not in (Status.APPROVED, Status.PARTIAL):
            raise PurchaseError("Only approved orders can receive goods.")
        items = {i.pk: i for i in po.items.select_for_update().select_related(
            "variant", "variant__product__category", "variant__product__base_unit", "unit")}
        if any(item.variant.product.business_entity_id != access.business_id for item in items.values()):
            raise PurchaseError("A product is unavailable for the current business.")
        receipt = GoodsReceipt.objects.create(purchase_order=po, warehouse=po.warehouse, received_by=user, note=note[:255])
        receipt.number = f"GRN-{receipt.pk:06d}"
        goods_value, received_lines = Decimal("0"), 0
        for line in lines:
            qty = Decimal(line["quantity"] or 0)
            if qty == 0:
                continue
            item = items.get(line["item"].pk)
            if item is None:
                raise PurchaseError("A line does not belong to this order.")
            _check_quantity(item.variant, item.unit, qty)
            if qty > item.remaining_quantity:
                raise PurchaseError(f"{item.variant.display_name}: only {item.remaining_quantity.normalize():f} "
                                    f"{item.unit.abbreviation} still to receive.")
            variant = item.variant
            base_qty = _base(variant, qty, item.unit)
            base_cost = (item.unit_cost * qty / base_qty).quantize(Decimal("0.0001"))
            try:
                expiry = line.get("expiry_date") if variant.product.requires_expiry else None
                # Separate deliveries without a supplier lot must not share a daily default.
                lot = (line.get("batch_number") or "").strip() or f"{receipt.number}-{item.pk}"
                batch = stock.resolve_batch(variant, lot, expiry)
            except StockError as exc:
                raise PurchaseError(str(exc))
            stock.update_average_cost(variant, base_qty, base_cost)
            stock.post_movement(
                warehouse=po.warehouse, variant=variant, quantity=base_qty, movement_type=StockMovement.Type.PURCHASE_RECEIPT,
                batch=batch, unit_cost=base_cost, user=user, reference_type="receipt", reference_id=receipt.pk,
                reference_label=receipt.number, note=f"{po.number} from {po.supplier.name}")
            item.received_quantity += qty
            item.save(update_fields=["received_quantity"])
            GoodsReceiptItem.objects.create(
                receipt=receipt, po_item=item, quantity=qty, base_quantity=base_qty, unit_cost=item.unit_cost,
                batch_number=batch.batch_number if batch else "", expiry_date=batch.expiry_date if batch else None)
            goods_value += qty * item.unit_cost
            received_lines += 1
        if not received_lines:
            raise PurchaseError("Enter a quantity to receive on at least one line.")
        ratio = (po.total / po.subtotal) if po.subtotal else Decimal("1")
        receipt.total = money(goods_value * ratio)
        receipt.save()
        fully = all(i.received_quantity >= i.quantity for i in items.values())
        po.status = Status.RECEIVED if fully else Status.PARTIAL
        po.save(update_fields=["status", "updated_at"])
        audit.record(Action.PURCHASE, "purchases", request=request, user=user, instance=receipt,
                     new={"order": po.number, "amount": receipt.total, "status": po.status},
                     message=f"Goods received: {receipt.number} for {po.number}")
    return receipt


# ------------------------------------------------------------------ payments and balances
def order_balance(po):
    return po.balance_due


def record_payment(*, supplier, user, amount, method, reference="", paid_on=None, note="", purchase_order=None, request=None,
                   branch=None):
    from .selectors import supplier_balance

    amount = money(amount)
    if amount <= 0:
        raise PurchaseError("The payment must be more than zero.")
    with transaction.atomic():
        access = PurchaseScope(user, branch=branch)
        supplier = _locked(access.suppliers, supplier)
        if purchase_order is not None:
            purchase_order = _locked(access.orders(), purchase_order)
            if purchase_order.supplier_id != supplier.pk:
                raise PurchaseError("That order belongs to a different supplier.")
            due = min(purchase_order.balance_due, supplier_balance(supplier, scope=access))
            scope = purchase_order.number
        else:
            due = supplier_balance(supplier, scope=access)
            scope = supplier.name
        if branch is not None and amount > due:
            raise PurchaseError("Payment exceeds the available balance. Review outstanding credits and payments.")
        if amount > due:
            raise PurchaseError(f"The payment of {amount:,.2f} is more than the {due:,.2f} currently owed on {scope}.")
        if reference and PurchasePayment.objects.filter(supplier=supplier, reference__iexact=reference[:80],
                                                        treasury_settlement__isnull=False).exists():
            raise PurchaseError("This payment reference is already linked to a treasury payment.")
        payment = PurchasePayment.objects.create(
            supplier=supplier, purchase_order=purchase_order, amount=amount, method=method, reference=reference[:80],
            paid_on=paid_on or dt.date.today(), note=note[:255], recorded_by=user)
        audit.record(Action.PURCHASE, "purchases", request=request, user=user, instance=payment,
                     new={"supplier": supplier.name, "amount": amount, "method": method},
                     message=f"Payment of {amount:,.2f} recorded for {supplier.name}")
    return payment


# ------------------------------------------------------------------ purchase returns
def create_return(*, supplier, warehouse, lines, reason, user, purchase_order=None, request=None):
    """Send goods back to a supplier. `lines`: dicts of variant, quantity (purchase unit), unit_cost."""
    if not lines:
        raise PurchaseError("Add at least one product to return.")
    with transaction.atomic():
        access = PurchaseScope(user)
        supplier, warehouse, variants = _purchase_inputs(access, supplier, warehouse, lines)
        if purchase_order is not None:
            purchase_order = _locked(access.orders().filter(supplier=supplier), purchase_order)
        ret = PurchaseReturn.objects.create(supplier=supplier, warehouse=warehouse, purchase_order=purchase_order,
                                            reason=reason[:255], created_by=user)
        ret.number = f"PRT-{ret.pk:06d}"
        credit = Decimal("0")
        for line in lines:
            variant = variants[line["variant"].pk]
            unit = variant.product.unit_for_purchase
            qty, cost = Decimal(line["quantity"]), Decimal(line["unit_cost"])
            _check_quantity(variant, unit, qty)
            if cost < 0:
                raise PurchaseError("Costs cannot be negative.")
            base_qty = _base(variant, qty, unit)
            PurchaseReturnItem.objects.create(purchase_return=ret, variant=variant, unit=unit, quantity=qty,
                                              base_quantity=base_qty, unit_cost=cost)
            for batch, part in stock.allocate(variant, warehouse, base_qty, allow_negative=False, include_expired=True):
                stock.post_movement(warehouse=warehouse, variant=variant, quantity=-part,
                                    movement_type=StockMovement.Type.SUPPLIER_RETURN, batch=batch, user=user,
                                    unit_cost=variant.cost_price, reference_type="purchase_return", reference_id=ret.pk,
                                    reference_label=ret.number, note=reason)
            credit += qty * cost
        ret.credit_amount = money(credit)
        ret.save()
        audit.record(Action.PURCHASE, "purchases", request=request, user=user, instance=ret,
                     new={"supplier": supplier.name, "credit": ret.credit_amount}, message=f"Purchase return {ret.number}")
    return ret
