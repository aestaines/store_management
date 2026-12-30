"""Read-only alerts inside the authorized Stock overview workspace."""
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING

from django.core.exceptions import PermissionDenied
from django.db.models import F, Q, Sum
from django.shortcuts import render
from django.utils import timezone

from apps.core import store_inventory
from apps.core.utils import day_start, listing_pagination, next_day_start
from .models import StockLevel, StockMovement, StockReservation
from .selectors import matching_stock
from .replenishment import ACTIVE

WINDOW = 30
COVER = 14
ZERO = Decimal(0)


def quantities(rows, amount="quantity"):
    return dict(rows.order_by().values("variant_id").annotate(
        amount=Sum(amount)).values_list("variant_id", "amount"))


def suggestion(available, reorder, minimum, sold, fractional):
    step = Decimal("0.001") if fractional else Decimal(1)
    above_level = (reorder // step + 1) * step if reorder > 0 else ZERO
    target = max(minimum, above_level, sold * COVER / WINDOW)
    return max(ZERO, target - available).quantize(step, rounding=ROUND_CEILING)


def stock_rows(variants, scope, levels, movement, today):
    usable = quantities(levels.filter(Q(batch__expiry_date__isnull=True) | Q(batch__expiry_date__gte=today)),
                        F("quantity") - F("quarantined"))
    reserved = quantities(StockReservation.active().filter(warehouse__in=scope, variant__in=variants))
    flows = {}
    if movement:
        flows = quantities(StockMovement.objects.filter(
            matching_stock(), warehouse__in=scope, variant__in=variants,
            movement_type__in=(StockMovement.Type.POS_SALE, StockMovement.Type.CUSTOMER_RETURN),
            created_at__gte=day_start(today - timedelta(days=WINDOW - 1)), created_at__lt=next_day_start(today)))

    # Keep lots, holds and movements separate to avoid multiplying quantities across joins.
    fields = ("pk", "product__reorder_level", "product__min_stock_level", "product__base_unit__allow_decimal")
    for pk, reorder, minimum, fractional in variants.order_by("product__name", "sku", "pk").values_list(*fields):
        held = reserved.get(pk, ZERO)
        available = usable.get(pk, ZERO) - held
        sold = -flows.get(pk, ZERO)
        order = suggestion(available, reorder, minimum, max(ZERO, sold), fractional)
        state = "out" if available <= 0 else "low" if available <= reorder else "ok"
        yield dict(pk=pk, available=available, held=held, sold=sold, order=order, state=state,
                   step=Decimal("0.001") if fractional else Decimal(1))


def dashboard(request, branch, variants, warehouses, scope, warehouse_id, transfers):
    params = request.GET
    tab = params["monitor"]
    keys = {"monitor", "warehouse", "q", "page", "per_page"}
    if any(k not in keys or len(v) != 1 for k, v in params.lists()):
        raise PermissionDenied
    workspace = request.inventory_overview_workspace

    def can(route):
        return store_inventory.visible(request.user, workspace, "inventory:" + route)

    movement = can("movement_list")
    expiry = can("expiry")
    transfer = can("transfer_list")
    labels = {"stock": "All SKUs", "out": "Out of stock", "low": "Low stock", "order": "Reorder"}
    if movement:
        labels.update(fast="Fastest moving", slow="Slowest moving")
    if expiry:
        labels.update(expired="Expired lots", soon="Expiring in 30 days", quarantine="Quarantined")
    if transfer:
        labels["pending"] = "Pending transfers"
    if tab not in labels:
        raise PermissionDenied

    today = timezone.localdate()
    q = params.get("q", "").strip()
    if q:
        variants = variants.filter(Q(product__name__icontains=q) | Q(sku__icontains=q) | Q(name__icontains=q))
    if not scope.exists():
        variants = variants.none()
    levels = StockLevel.objects.filter(matching_stock(), warehouse__in=scope, variant__in=variants)
    counts = dict.fromkeys(labels, 0)
    rows = []
    for row in stock_rows(variants, scope, levels, movement, today):
        state, available, sold = row["state"], row["available"], row["sold"]
        categories = ["stock"]
        if state != "ok":
            categories.append(state)
        if row["order"]:
            categories.append("order")
        if movement and sold > 0:
            categories.append("fast")
        if movement and available > 0:
            categories.append("slow")
        for key in categories:
            counts[key] += 1
        if tab in categories:
            rows.append(row)
    if tab in ("fast", "slow"):
        rows.sort(key=lambda r: r["sold"], reverse=tab == "fast")
    elif tab in ("low", "out", "order"):
        rows.sort(key=lambda r: r["available"])

    if expiry:
        lots = levels.filter(quantity__gt=0, batch__expiry_date__lte=today + timedelta(days=30))
        for key, query in (("quarantine", levels.filter(quarantined__gt=0)),
                           ("expired", lots.filter(batch__expiry_date__lt=today)),
                           ("soon", lots.filter(batch__expiry_date__gte=today))):
            counts[key] = query.count()
            if tab == key:
                rows = query.select_related("warehouse", "batch", "variant__product__base_unit").order_by(
                    "batch__expiry_date", "pk")
    if transfer:
        pending = transfers(request.user, workspace).filter(
            Q(from_warehouse__in=scope) | Q(to_warehouse__in=scope), status__in=ACTIVE)
        if q:
            pending = pending.filter(items__variant__in=variants).distinct()
        counts["pending"] = pending.count()
        if tab == "pending":
            rows = pending.order_by("-created_at", "-pk")
    paging = listing_pagination(request, rows)
    if tab not in ("expired", "soon", "pending", "quarantine"):
        page = paging["page_obj"]
        products = variants.select_related("product__base_unit").defer("cost_price").in_bulk(
            [r["pk"] for r in page])
        for row in page:
            row["variant"] = products[row["pk"]]
    from .lot_removal import access
    from apps.purchases.planning import allowed
    return render(request, "inventory/monitor.html", {
        "lot_rights": access(request.user, workspace) if tab in ("soon", "expired", "quarantine") else {},
        "can_plan": allowed(request.user, workspace),
        "title": "Inventory monitor", "branch": branch,
        "warehouses": warehouses, "selected": warehouse_id, "q": q, "tab": tab, "movement": movement,
        "tabs": [(key, label, counts[key]) for key, label in labels.items()],
        "updated": timezone.now(), "window": WINDOW, "cover": COVER, **paging,
    })
