"""Retail storefront capacity, sharing the inventory/POS reservation ledger."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_FLOOR

from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.catalog.business_scope import business_variants
from apps.catalog.models import ProductVariant, Product, RecipeIngredient
from apps.catalog.services import conversion_factor, ConversionError
from apps.inventory import services as stock
from apps.inventory.models import StockReservation
from apps.sales import recipes
from apps.sales.services import menu_selection, SaleError
from apps.stores.models import Warehouse

MAX = Decimal("1000000")
REF = "online_order"
HOLD_MINUTES = 30


def location(branch):
    rows = list(Warehouse.objects.filter(store=branch, is_active=True, is_default=True)[:2])
    return rows[0] if len(rows) == 1 and branch.is_active else None


def step(variant):
    return Decimal(".001") if variant.product.unit_for_sale.allow_decimal and not variant.product.made_to_order else Decimal(1)


def specifications(variants, warehouse):
    """One shared stock projection; no ingredient identity is returned to the buyer."""
    parts = defaultdict(list)
    ids = {v.pk for v in variants}
    products = {v.product_id for v in variants if v.product.made_to_order}
    for part in RecipeIngredient.objects.filter(product_id__in=products):
        parts[part.product_id].append(part)
        ids.add(part.variant_id)
    valid = set(business_variants(ProductVariant.objects.all(), warehouse.store.business_entity_id).filter(
        pk__in=ids, is_active=True, product__is_active=True, product__made_to_order=False,
        product__base_unit__is_active=True).values_list("pk", flat=True)) if warehouse else set()
    balances = stock.available_quantities(valid, warehouse) if warehouse else defaultdict(Decimal)
    factors = {}
    for v in variants:
        try:
            factors[v.pk] = conversion_factor(v.product.unit_for_sale, v.product.base_unit, v.product)
        except ConversionError:
            factors[v.pk] = Decimal(0)
    return parts, valid, balances, factors


def needs(variant, selection, data):
    parts, valid, _, factors = data
    p = variant.product
    if (not variant.is_active or not p.is_active or not p.unit_for_sale.is_active
            or factors[variant.pk] <= 0 or (variant.measure_mode == "weight" and variant.pack_mode == "shelf")):
        return {}
    if not p.made_to_order:
        return {variant.pk: factors[variant.pk]} if variant.pk in valid else {}
    try:
        menu_selection(p, selection or None)
    except SaleError:
        return {}
    required = recipes.requirements(parts[p.pk], recipes.selected(p, selection or None))
    if not required or any(key not in valid or amount <= 0 for key, amount in required.items()):
        return {}
    return required


def maximum(variant, selection, data, balances=None):
    """Maximum selling units for an exact option selection, rounded down."""
    required = needs(variant, selection, data)
    if not required:
        return Decimal(0)
    balances = data[2] if balances is None else balances
    limit = min(MAX, *(max(Decimal(0), balances.get(key, Decimal(0))) / amount for key, amount in required.items()))
    increment = step(variant)
    return (limit / increment).to_integral_value(rounding=ROUND_FLOOR) * increment


def quantity_string(qty):
    return format(qty, "f").rstrip("0").rstrip(".") if "." in format(qty, "f") else format(qty, "f")


def cart_capacity(rows, warehouse):
    """Available amounts after accounting for the other selected priced lines.

    Quote-only items can be requested for future supply but cannot become a
    regular order. Cart contents never reserve any actual stock.
    """
    eligible = [r for r in rows if r["item"]]
    data = specifications([r["listing"].variant for r in eligible], warehouse)
    demand = defaultdict(Decimal)
    required = {}
    for row in eligible:
        variant = row["listing"].variant
        line = row["line"]
        priced = row["item"]["retail"] is not None or row["item"]["trade"] is not None
        row["requires_quote"] = not priced
        per = needs(variant, line.menu_selection, data)
        required[line.pk] = per
        if line.selected and priced:
            for key, amount in per.items():
                demand[key] += amount * line.quantity
    for row in eligible:
        variant = row["listing"].variant
        line = row["line"]
        per = required[line.pk]
        balances = {key: amount - demand[key] + (per.get(key, 0) * line.quantity
                    if line.selected and not row["requires_quote"] else 0)
                    for key, amount in data[2].items()}
        cap = maximum(variant, line.menu_selection, data, balances)
        row["available_quantity"] = cap
        row["stock_short"] = not row["requires_quote"] and line.quantity > cap
        if not warehouse:
            row["stock_reason"] = "The seller has no available sales location. Contact the seller."
        elif not per and variant.product.made_to_order:
            row["stock_reason"] = "Preparation capacity is not configured for these options. Contact the seller."
        elif not per:
            row["stock_reason"] = "Inventory is unavailable for this selling configuration. Contact the seller."
        row["can_increase"] = row["can_increase"] and (row["requires_quote"] or line.quantity + 1 <= cap)
    return rows


def orderable_line_ids(rows, warehouse):
    """Choose whole selected lines, using one shared ingredient/stock budget."""
    data = specifications([row["listing"].variant for row in rows], warehouse)
    balances = defaultdict(Decimal, data[2])
    keep = []
    total = Decimal(0)
    for row in rows:
        line, variant = row["line"], row["listing"].variant
        qty = line.quantity
        per = needs(variant, line.menu_selection, data)
        if not per or qty % step(variant) or qty > maximum(variant, line.menu_selection, data, balances):
            continue
        # Do not suggest a line whose inventory amount cannot be represented.
        if any(amount * qty != stock.q3(amount * qty) for amount in per.values()):
            continue
        keep.append(line.pk)
        for key, amount in per.items():
            balances[key] -= amount * qty
        item = row["item"]
        price = item["trade"] if item["trade"] is not None else item["retail"]
        total += (qty * price).quantize(Decimal("0.01"))
    return keep if total > 0 else []


def add_capacity(actor, storefront, variant, selection, listing_id, *, exclude_line=None):
    """Additional units available for the exact option, net of priced cart demand."""
    from .services import cart_rows, cart_items
    warehouse = location(storefront.branch)
    cart = cart_rows(actor, storefront).first()
    rows = cart_items(actor, storefront, cart, include_capacity=False) if cart else []
    priced = [r for r in rows if r["item"] and (r["item"]["retail"] is not None or r["item"]["trade"] is not None)
              and (r["line"].selected or r["line"].listing_id == listing_id)]
    data = specifications([variant] + [r["listing"].variant for r in priced], warehouse)
    balances = defaultdict(Decimal, data[2])
    for row in priced:
        line = row["line"]
        if line.pk == exclude_line:
            continue
        for key, amount in needs(row["listing"].variant, line.menu_selection, data).items():
            balances[key] -= amount * line.quantity
    return maximum(variant, selection, data, balances)


def locked_demand(lines, warehouse):
    """Lock products then all variants/ingredients before assessing availability.

    The lock sequence follows POS fulfillment locks and the stock movement
    writer's variant locks. Call inside the tenant-coordinated transaction.
    """
    if not warehouse or not warehouse.is_active or warehouse.store_id is None:
        raise ValidationError("The storefront has no active sales location.")
    product_ids = {line["variant"].product_id for line in lines}
    list(Product.objects.select_for_update().filter(pk__in=product_ids).order_by("pk"))
    ingredient_ids = set(RecipeIngredient.objects.filter(product_id__in=product_ids).values_list("variant_id", flat=True))
    target_ids = {line["variant"].pk for line in lines}
    ids = target_ids | ingredient_ids
    locked = {v.pk: v for v in business_variants(ProductVariant.objects.all(), warehouse.store.business_entity_id)
              .filter(pk__in=ids).select_for_update().order_by("pk")}
    if not target_ids.issubset(locked):
        raise ValidationError("An ordered product is unavailable.")
    # Refresh product configuration after locking; never trust a stale price or recipe.
    variants = list(ProductVariant.objects.filter(pk__in=target_ids).select_related(
        "product__base_unit", "product__selling_unit"))
    by_id = {v.pk: v for v in variants}
    data = specifications(variants, warehouse)
    required = defaultdict(Decimal)
    for line in lines:
        v = by_id[line["variant"].pk]
        qty = line["quantity"]
        if (v.product.unit_for_sale.abbreviation != line["unit"] or qty <= 0 or qty % step(v)):
            raise ValidationError("Product selling units changed. Review the order quantities.")
        per = needs(v, line["menu_selection"], data)
        if not per:
            raise ValidationError(f"{v.display_name} is unavailable for this configuration.")
        for key, amount in per.items():
            base = amount * qty
            # Do not round away inventory or reserve an unrecordable quantity.
            if base != stock.q3(base) or base <= 0 or base > Decimal("99999999999.999"):
                raise ValidationError(f"Review selling quantities for {v.display_name}.")
            required[key] += base
    try:
        prepared = [{"variant": by_id[line["variant"].pk], "quantity": line["quantity"],
                     "base_qty": stock.q3(line["quantity"] * data[3][line["variant"].pk]),
                     "selection": line["menu_selection"] or None} for line in lines]
        _, actual, _ = recipes.stock_requirements(prepared, warehouse.store)
    except stock.StockError as exc:
        raise ValidationError(str(exc)) from exc
    if dict(actual) != dict(required):
        raise ValidationError("The required stock could not be represented exactly.")
    if any(qty > Decimal("99999999999.999") for qty in required.values()):
        raise ValidationError("The order quantity is too large.")
    return dict(required)


def order_lines(order):
    return [dict(variant=line.variant, quantity=line.quantity, unit=line.unit,
                 menu_selection=line.menu_selection, reference_price=line.reference_price)
            for line in order.lines.select_related("variant__product__base_unit", "variant__product__selling_unit")]


def reservation_rows(order):
    return StockReservation.objects.filter(reference_type=REF, reference_id=str(order.pk),
                                           warehouse_id=order.fulfillment_warehouse_id)


def held_demand(order):
    return dict(reservation_rows(order).values_list("variant_id", "quantity"))


def validate_demand(order, warehouse, required):
    balances = stock.available_quantities(required.keys(), warehouse)
    if order and order.fulfillment_warehouse_id == warehouse.pk:
        for key, qty in reservation_rows(order).filter(
                expires_at__isnull=True).values_list("variant_id", "quantity"):
            balances[key] += qty
        for key, qty in reservation_rows(order).filter(
                expires_at__gt=timezone.now()).values_list("variant_id", "quantity"):
            balances[key] += qty
    if any(balances[key] < amount for key, amount in required.items()):
        raise ValidationError("Not enough sellable stock or preparation capacity. Reduce the order quantities or contact the seller.")


def reserve(order, lines, *, confirmed=False):
    warehouse = location(order.branch)
    if not warehouse or (order.fulfillment_warehouse_id and order.fulfillment_warehouse_id != warehouse.pk):
        raise ValidationError("The sales location changed. Cancel the unpaid order and request a new one.")
    required = locked_demand(lines, warehouse)
    previous = held_demand(order) if order.fulfillment_warehouse_id else {}
    if previous and previous != required:
        raise ValidationError("The product units or recipe requirements changed. Review the order before payment.")
    validate_demand(order, warehouse, required)
    order.fulfillment_warehouse = warehouse
    order.save(update_fields=["fulfillment_warehouse"])
    reservation_rows(order).delete()
    expires = None if confirmed else order.created_at + timedelta(minutes=HOLD_MINUTES)
    StockReservation.objects.bulk_create([
        StockReservation(warehouse=warehouse, variant_id=key, quantity=qty, reference_type=REF,
                         reference_id=str(order.pk), expires_at=expires)
        for key, qty in sorted(required.items())
    ])


def release(order):
    if order.fulfillment_warehouse_id:
        reservation_rows(order).delete()


def confirm_capacity(order):
    if order.fulfillment_warehouse_id:
        reserve(order, order_lines(order), confirmed=True)


def note_context(order):
    if not order.fulfillment_warehouse_id:
        return {}
    if order.sale_id:
        return {"reservation_label": "Posted to sales"}
    if order.status in {"cancelled", "rejected", "completed"}:
        return {"reservation_label": "Released"}
    if order.status in {"submitted", "review"}:
        expires = order.created_at + timedelta(minutes=HOLD_MINUTES)
        return {"reservation_label": "Reserved awaiting confirmation" if expires > timezone.now() else "Reservation expired · subject to stock recheck",
                "reservation_until": expires}
    return {"reservation_label": "Reserved for fulfillment"}
