"""Every stock change goes through post_movement(): it keeps StockLevel and the ledger in step."""
import datetime as dt
from decimal import Decimal
from itertools import groupby

from django.db import IntegrityError, transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.catalog.models import ProductVariant
from apps.stores.models import Warehouse
from .selectors import matching_stock
from apps.core.tables import format_qty

from .models import Batch, StockCount, StockCountItem, StockLevel, StockMovement, StockReservation, StockTransfer, StockTransferItem

Type = StockMovement.Type
Q3 = Decimal("0.001")


class StockError(Exception):
    """A stock operation that cannot be done (shown to the user as-is)."""


class InsufficientStock(StockError):
    def __init__(self, variant, available, requested):
        self.variant, self.available, self.requested = variant, available, requested
        super().__init__(f"Not enough stock for {variant.display_name}: {format_qty(max(available, 0))} available, "
                         f"{format_qty(requested)} needed.")


def q3(value):
    return Decimal(value).quantize(Q3)


# ------------------------------------------------------------------ levels and ledger
def _location(warehouse, user, request, *, transfer_destination=False):
    locations = Warehouse.objects.select_related("store")
    if user is not None:
        from apps.accounts.tenant_access import tenant_warehouses
        workspace = getattr(request, "inventory_overview_workspace", None)
        locations = tenant_warehouses(user, workspace_business=getattr(workspace, "business_id", None))
        if workspace is not None and not transfer_destination:
            locations = locations.filter(store_id=workspace.branch_id)
    current = locations.filter(pk=warehouse.pk).first()
    if current is None:
        raise StockError("This location is unavailable.")
    return current


def _check_product(warehouse, variant, batch=None):
    business_id = Warehouse.objects.values_list("store__business_entity_id", flat=True).get(pk=warehouse.pk)
    if not ProductVariant.objects.select_for_update().filter(
        pk=variant.pk, product__business_entity_id=business_id, product__made_to_order=False,
    ).exists():
        raise StockError("This product is unavailable at this location.")
    if batch is not None and not Batch.objects.filter(pk=batch.pk, variant=variant).exists():
        raise StockError("This batch does not belong to the selected product.")


def _lock_level(warehouse, variant, batch):
    key = batch.pk if batch else 0
    lookup = dict(warehouse=warehouse, variant=variant, lot_key=key)
    try:
        return StockLevel.objects.select_for_update().get(**lookup)
    except StockLevel.DoesNotExist:
        pass
    try:
        with transaction.atomic():
            StockLevel.objects.create(warehouse=warehouse, variant=variant, batch=batch, quantity=0)
    except IntegrityError:
        pass  # another request created it first
    return StockLevel.objects.select_for_update().get(**lookup)


def post_movement(*, warehouse, variant, quantity, movement_type, batch=None, unit_cost=None, user=None,
                  reference_type="", reference_id="", reference_label="", note="", allow_negative=None, from_quarantine=False):
    """Change stock by a signed `quantity` (base unit) and write the matching ledger row."""
    quantity = q3(quantity)
    if quantity == 0:
        raise StockError("The quantity cannot be zero.")
    with transaction.atomic():
        _check_product(warehouse, variant, batch)
        level = _lock_level(warehouse, variant, batch)
        if allow_negative is None:
            allow_negative = warehouse.store.allow_negative_stock
        new_balance = level.quantity + quantity
        if from_quarantine:
            if quantity >= 0 or movement_type not in (Type.EXPIRED, Type.ADJUSTMENT, Type.SUPPLIER_RETURN):
                raise StockError("Invalid quarantine disposition.")
            if -quantity > level.quarantined:
                raise StockError("The selected batch does not have enough quarantined units.")
            level.quarantined += quantity
            level.quarantine_version += 1
        elif level.quarantined and new_balance < level.quarantined:
            raise StockError("This would use quarantined stock. Review the batch first.")
        if level.packed and new_balance < level.packed + level.quarantined:
            raise StockError("This quantity includes sealed packages. Reconcile them at the weighing station first.")
        if new_balance < 0 and not allow_negative:
            raise InsufficientStock(variant, level.quantity, -quantity)
        level.quantity = new_balance
        level.save(update_fields=["quantity", "updated_at", "quarantined", "quarantine_version"])
        return StockMovement.objects.create(
            warehouse=warehouse, variant=variant, batch=batch, movement_type=movement_type, quantity=quantity,
            balance_after=new_balance, unit_cost=unit_cost, reference_type=reference_type,
            reference_id=str(reference_id), reference_label=reference_label, note=note[:255], created_by=user,
        )


# ------------------------------------------------------------------ availability
def on_hand(variant, warehouse=None):
    qs = StockLevel.objects.filter(matching_stock(), variant=variant)
    if warehouse is not None:
        qs = qs.filter(warehouse=warehouse)
    return qs.aggregate(t=Sum("quantity"))["t"] or Decimal("0")


def _sellable_levels(warehouse, today):
    return StockLevel.objects.filter(matching_stock(), warehouse=warehouse).filter(
        Q(batch__isnull=True) | Q(batch__expiry_date__isnull=True) | Q(batch__expiry_date__gte=today))


def available_quantities(ids, warehouse, exclude_hold=None, *, exclude_kiosk=None):
    from collections import defaultdict
    levels = _sellable_levels(warehouse, timezone.localdate()).filter(variant_id__in=ids)
    reservations = StockReservation.active().filter(warehouse=warehouse, variant_id__in=ids)
    if exclude_kiosk is not None:
        reservations = reservations.exclude(reference_type="kiosk", reference_id=str(exclude_kiosk))
    if exclude_hold is not None:
        reservations = reservations.exclude(reference_type="hold", reference_id=str(exclude_hold))
    balances = defaultdict(Decimal)
    for row in levels.values("variant_id").annotate(qty=Sum(F("quantity") - F("quarantined") - F("packed"))):
        balances[row["variant_id"]] = row["qty"]
    for row in reservations.values("variant_id").annotate(qty=Sum("quantity")):
        balances[row["variant_id"]] -= row["qty"]
    return balances


def sellable_on_hand(variant, warehouse, today=None):
    """Stock that may be sold: expired batches do not count."""
    today = today or timezone.localdate()
    qs = _sellable_levels(warehouse, today).filter(variant=variant)
    return qs.aggregate(t=Sum(F("quantity") - F("quarantined") - F("packed")))["t"] or Decimal("0")


def has_quarantine(variant, warehouse):
    return StockLevel.objects.filter(variant=variant, warehouse=warehouse, quarantined__gt=0).exists()


def reserved_quantity(variant, warehouse, exclude_hold=None):
    qs = StockReservation.active().filter(variant=variant, warehouse=warehouse)
    if exclude_hold is not None:
        qs = qs.exclude(reference_type="hold", reference_id=str(exclude_hold))
    return qs.aggregate(t=Sum("quantity"))["t"] or Decimal("0")


def available_for_sale(variant, warehouse, exclude_hold=None):
    return sellable_on_hand(variant, warehouse) - reserved_quantity(variant, warehouse, exclude_hold)


def _expiry(level):
    return level.batch.expiry_date if level.batch_id and level.batch.expiry_date else dt.date.max


def _fifo_layers(levels, variant, warehouse):
    """Within an expiry group, current balances are the newest surviving inbound units.

    A lot can be replenished after other lots have arrived. Reconstruct its remaining
    receipt layers only for ties, using this location's ledger, not a global lot date.
    """
    if len(levels) == 1:
        return [(levels[0].batch, levels[0].quantity)]
    remaining = {level.batch_id: level.quantity for level in levels}
    lots = Q(batch_id__in=[pk for pk in remaining if pk is not None])
    if None in remaining:
        lots |= Q(batch_id__isnull=True)
    incoming = StockMovement.objects.filter(
        lots, warehouse=warehouse, variant=variant, quantity__gt=0,
    ).order_by("-created_at", "-pk").values_list("batch_id", "quantity", "created_at", "pk")
    layers = []
    for batch_id, qty, when, pk in incoming.iterator(chunk_size=64):
        if batch_id not in remaining:
            continue
        units = min(qty, remaining[batch_id])
        layers.append((when, pk, batch_id, units))
        remaining[batch_id] -= units
        if not remaining[batch_id]:
            del remaining[batch_id]
        if not remaining:
            break
    # Imported opening balances may have no ledger history.
    batches = {level.batch_id: level.batch for level in levels}
    for level in levels:
        if level.batch_id in remaining:
            layers.append((level.created_at, level.pk, level.batch_id, remaining[level.batch_id]))
    return [(batches[batch_id], units) for _, _, batch_id, units in sorted(layers, key=lambda r: r[:2])]


def allocate(variant, warehouse, quantity, *, allow_negative=False, include_expired=False):
    """Choose which batches to take `quantity` from, earliest expiry first.

    Returns a list of (batch_or_None, quantity). Rows are locked for the caller's transaction.
    """
    quantity = q3(quantity)
    today = timezone.localdate()
    levels = list(StockLevel.objects.select_for_update().filter(
        matching_stock(), warehouse=warehouse, variant=variant, quantity__gt=0).select_related("batch"))
    # A shortage must not turn into an unbatched negative sale while a lot is isolated.
    if any(level.quarantined or level.packed for level in levels):
        allow_negative = False
        for level in levels:
            level.quantity -= level.quarantined + level.packed
        levels = [level for level in levels if level.quantity > 0]
    if not include_expired:
        levels = [l for l in levels if not (l.batch and l.batch.expiry_date and l.batch.expiry_date < today)]
    levels.sort(key=_expiry)
    remaining, plan = quantity, []
    for _, group in groupby(levels, key=_expiry):
        for batch, units in _fifo_layers(list(group), variant, warehouse):
            take = min(units, remaining)
            if take > 0:
                plan.append((batch, take))
                remaining -= take
            if remaining <= 0:
                return plan
    if remaining > 0:
        if not allow_negative:
            raise InsufficientStock(variant, quantity - remaining, quantity)
        plan.append((None, remaining))
    return plan


# ------------------------------------------------------------------ cost, batches
def update_average_cost(variant, base_quantity, base_unit_cost):
    """Moving-average cost per base unit, updated when stock is received."""
    base_quantity, base_unit_cost = Decimal(base_quantity), Decimal(base_unit_cost)
    old_stock = max(on_hand(variant), Decimal("0"))
    total = old_stock + base_quantity
    if total <= 0:
        return
    if old_stock == 0 or variant.cost_price == 0:
        new_cost = base_unit_cost
    else:
        new_cost = (old_stock * variant.cost_price + base_quantity * base_unit_cost) / total
    variant.cost_price = new_cost.quantize(Decimal("0.0001"))
    variant.save(update_fields=["cost_price", "updated_at"])


def get_or_create_batch(variant, batch_number, expiry_date=None):
    batch, created = Batch.objects.get_or_create(variant=variant, batch_number=batch_number,
                                                 defaults={"expiry_date": expiry_date})
    if not created and expiry_date and batch.expiry_date and batch.expiry_date != expiry_date:
        raise StockError(f"Batch {batch_number} already exists with expiry {batch.expiry_date:%b %d, %Y}.")
    if not created and expiry_date and not batch.expiry_date:
        batch.expiry_date = expiry_date
        batch.save(update_fields=["expiry_date", "updated_at"])
    return batch


def resolve_batch(variant, batch_number, expiry_date):
    """Batch for incoming stock of a variant, honouring the product's tracking flags."""
    product = variant.product
    if product.requires_expiry and not expiry_date:
        raise StockError(f"{variant.display_name} needs an expiry date.")
    if not product.requires_batches:
        return None
    return get_or_create_batch(variant, (batch_number or "").strip() or f"LOT-{dt.date.today():%Y%m%d}", expiry_date)


# ------------------------------------------------------------------ adjustments
def adjust_stock(*, warehouse, variant, quantity, reason, user, batch_number="", expiry_date=None, note="", request=None,
                 adjustment_key=None):
    """Manual stock change. `reason` is adjustment (signed), damaged or expired (always removes stock)."""
    quantity = q3(quantity)
    if reason in (Type.DAMAGED, Type.EXPIRED):
        quantity = -abs(quantity)
    if quantity == 0:
        raise StockError("The quantity cannot be zero.")
    reference = dict(reference_type="stock_adjustment", reference_id=adjustment_key,
                     reference_label=f"ADJ-{adjustment_key[:10]}") if adjustment_key else {}
    movements = []
    with transaction.atomic():
        warehouse = _location(warehouse, user, request)
        _check_product(warehouse, variant)
        if quantity > 0:
            batch = resolve_batch(variant, batch_number, expiry_date) if variant.product.requires_batches else None
            movements.append(post_movement(warehouse=warehouse, variant=variant, quantity=quantity, movement_type=reason,
                                           batch=batch, user=user, note=note, unit_cost=variant.cost_price, **reference))
        else:
            allow = warehouse.store.allow_negative_stock
            for batch, part in allocate(variant, warehouse, -quantity, allow_negative=allow, include_expired=True):
                movements.append(post_movement(warehouse=warehouse, variant=variant, quantity=-part, movement_type=reason,
                                               batch=batch, user=user, note=note, unit_cost=variant.cost_price, **reference))
        audit.record(audit.Action.INVENTORY, "inventory", request=request, user=user, instance=variant,
                     new={"change": quantity, "reason": reason, "warehouse": str(warehouse), **reference},
                     message=f"{dict(Type.choices)[reason]}: {format_qty(quantity)} {variant.product.base_unit.abbreviation} of {variant.display_name}")
    return movements


# ------------------------------------------------------------------ transfers
def transfer_stock(*, from_warehouse, to_warehouse, lines, user, note="", request=None):
    """Move stock between two locations. `lines` is a list of (variant, base_quantity)."""
    if from_warehouse.store.business_entity_id != to_warehouse.store.business_entity_id:
        raise StockError("Transfers must stay within one business.")
    if from_warehouse.pk == to_warehouse.pk:
        raise StockError("Choose two different locations.")
    if not lines:
        raise StockError("Add at least one product to transfer.")
    with transaction.atomic():
        from_warehouse = _location(from_warehouse, user, request)
        to_warehouse = _location(to_warehouse, user, request, transfer_destination=True)
        if from_warehouse.store.business_entity_id != to_warehouse.store.business_entity_id:
            raise StockError("Transfers must stay within one business.")
        transfer = StockTransfer.objects.create(from_warehouse=from_warehouse, to_warehouse=to_warehouse,
                                                note=note[:255], created_by=user)
        transfer.number = f"TRF-{transfer.pk:06d}"
        transfer.save(update_fields=["number"])
        for variant, quantity in lines:
            _check_product(from_warehouse, variant)
            quantity = q3(quantity)
            if quantity <= 0:
                raise StockError("Transfer quantities must be greater than zero.")
            for batch, part in allocate(variant, from_warehouse, quantity,
                                        allow_negative=from_warehouse.store.allow_negative_stock, include_expired=True):
                ref = dict(reference_type="transfer", reference_id=transfer.pk, reference_label=transfer.number)
                post_movement(warehouse=from_warehouse, variant=variant, quantity=-part, movement_type=Type.TRANSFER_OUT,
                              batch=batch, user=user, note=note, unit_cost=variant.cost_price, **ref)
                post_movement(warehouse=to_warehouse, variant=variant, quantity=part, movement_type=Type.TRANSFER_IN,
                              batch=batch, user=user, note=note, unit_cost=variant.cost_price, **ref)
                StockTransferItem.objects.create(transfer=transfer, variant=variant, batch=batch, quantity=part)
        audit.record(audit.Action.INVENTORY, "inventory", request=request, user=user, instance=transfer,
                     new={"from": str(from_warehouse), "to": str(to_warehouse), "lines": len(lines)},
                     message=f"Stock transfer {transfer.number}")
    return transfer


# ------------------------------------------------------------------ physical counts
def create_count(*, warehouse, user, note="", category=None, request=None, blind=True):
    with transaction.atomic():
        warehouse = _location(warehouse, user, request)
        managed = bool(getattr(request, "inventory_overview_workspace", None))
        count = StockCount.objects.create(warehouse=warehouse, note=note[:255], created_by=user,
                                          requires_review=managed, blind=managed and blind)
        count.number = f"CNT-{count.pk:06d}"
        count.save(update_fields=["number"])
        levels = StockLevel.objects.filter(matching_stock(), warehouse=warehouse).exclude(quantity=0).select_related("variant")
        if category is not None:
            levels = levels.filter(variant__product__category=category)
        StockCountItem.objects.bulk_create([
            StockCountItem(count=count, variant=l.variant, batch=l.batch, expected_quantity=l.quantity) for l in levels
        ])
    return count


def apply_count(count, user, request=None):
    """Adjust stock to the counted figures. Differences are measured against stock right now."""
    with transaction.atomic():
        count = StockCount.objects.select_for_update().get(pk=count.pk)
        if count.requires_review or getattr(request, "inventory_overview_workspace", None):
            raise StockError("This count requires independent approval.")
        if count.status != StockCount.Status.OPEN:
            raise StockError("This count has already been closed.")
        count.warehouse = _location(count.warehouse, user, request)
        adjusted = 0
        for item in count.items.select_for_update().select_related("variant", "batch"):
            _check_product(count.warehouse, item.variant, item.batch)
            if item.counted_quantity is None:
                continue
            level = _lock_level(count.warehouse, item.variant, item.batch)
            diff = item.counted_quantity - level.quantity
            if diff != 0:
                post_movement(warehouse=count.warehouse, variant=item.variant, quantity=diff,
                              movement_type=Type.ADJUSTMENT, batch=item.batch, user=user, allow_negative=True,
                              reference_type="count", reference_id=count.pk, reference_label=count.number,
                              note=f"Stock count {count.number}", unit_cost=item.variant.cost_price)
                adjusted += 1
        count.status = StockCount.Status.APPLIED
        count.applied_at = timezone.now()
        count.save(update_fields=["status", "applied_at", "updated_at"])
        audit.record(audit.Action.INVENTORY, "inventory", request=request, user=user, instance=count,
                     new={"lines_adjusted": adjusted}, message=f"Stock count {count.number} applied ({adjusted} adjustments)")
    return adjusted
