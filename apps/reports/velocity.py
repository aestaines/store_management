"""Observed POS demand by stock SKU, including recipe consumption."""
from collections import Counter, defaultdict
from dataclasses import replace
from decimal import Decimal

from django.utils import timezone

from apps.core.utils import day_start, next_day_start
from apps.inventory.models import StockLevel, StockMovement
from apps.inventory.monitor import stock_rows
from apps.inventory.selectors import matching_stock
from .registry import ReportData, _inventory_variants

BANDS = {"fast": "Fast-moving", "steady": "Steady", "slow": "Slow-moving",
         "idle": "Non-moving", "unknown": "No use, none available"}
ACTIONS = {"order": "Review replenishment", "idle": "Review idle stock",
           "check": "Check availability", "watch": "Monitor"}


def definition(report):
    return replace(report, title="Product movement analysis", func=analyse, options=(
        ("band", "Movement", [("", "All groups"), *BANDS.items()]),
        ("priority", "Action", [("", "All actions"), *ACTIONS.items()]),
    ))


def classify(days, period, available):
    if not days:
        return "idle" if available > 0 else "unknown"
    if days * 2 >= period:
        return "fast"
    return "steady" if days * 5 >= period else "slow"


def analyse(scope, start, end, params):
    period = (end - start).days + 1
    variants = _inventory_variants(scope).filter(is_active=True, product__is_active=True)
    levels = StockLevel.objects.filter(matching_stock(), warehouse__in=scope.warehouses, variant__in=variants)
    current = {row["pk"]: row for row in stock_rows(variants, scope.warehouses, levels, False, timezone.localdate())}
    movements = StockMovement.objects.filter(
        matching_stock(), warehouse__in=scope.warehouses, variant__in=variants,
        created_at__gte=day_start(start), created_at__lt=next_day_start(end),
        movement_type__in=(StockMovement.Type.POS_SALE, StockMovement.Type.CUSTOMER_RETURN))
    used, returned, dates = Counter(), Counter(), defaultdict(set)
    # Convert timestamps locally even on installations without MySQL time zone tables.
    for pk, kind, qty, stamp in movements.order_by().values_list(
            "variant_id", "movement_type", "quantity", "created_at").iterator(chunk_size=1000):
        if kind == StockMovement.Type.POS_SALE and qty < 0:
            used[pk] -= qty
            dates[pk].add(timezone.localdate(stamp))
        elif kind == StockMovement.Type.CUSTOMER_RETURN and qty > 0:
            returned[pk] += qty

    rows, counts = [], Counter()
    for variant in variants.select_related("product__base_unit").iterator():
        pk = variant.pk
        stock = current[pk]
        available = stock["available"]
        days = len(dates[pk])
        band = classify(days, period, available)
        net = used[pk] - returned[pk]
        cover = max(Decimal(0), available) * period / net if net > 0 else None
        if band == "idle":
            action = "idle"
        elif cover is not None and (stock["state"] != "ok" or cover < 7):
            action = "order"
        elif available <= 0:
            action = "check"
        else:
            action = "watch"
        if (params["band"] and params["band"] != band) or (params["priority"] and params["priority"] != action):
            continue
        counts[band] += 1
        rows.append([variant.sku, variant.display_name, BANDS[band], ACTIONS[action], available,
                     variant.product.base_unit.abbreviation, days, used[pk], returned[pk], net,
                     round(cover, 2) if cover is not None else None, max(dates[pk], default=None)])
    rows.sort(key=lambda row: (-row[6], -row[9], row[0]))
    return ReportData(
        ["SKU", "Product", "Movement", "Action", "Available now", "Unit", "Active days",
         "Used", "Returned", "Net used", "Days of cover", "Last use in period"], rows,
        summary=[(label, counts[key]) for key, label in BANDS.items()])
