"""Owner's local-day POS totals and operational alerts. No changes to accounting records."""
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Count, F, Q, Sum
from django.utils import timezone

from . import collections, collection_reviews, drawers
from .models import CashierShift, DrawerPickup, InvoiceSeries, Payment, Sale, SaleReturn

LONG_SHIFT_HOURS = 12
GROUPS = {
    "branch": ("store_id", "store__name", "store__code"),
    "terminal": ("terminal_id", "store__name", "terminal__code"),
    "cashier": ("cashier_id", "cashier__username"),
}


def daily_sales(stores, start, end, group, page):
    # Independent aggregations avoid multiplying a sale by its payments or returns.
    base = Sale.objects.filter(store_id__in=stores, terminal__store_id=F("store_id"),
                               warehouse__store_id=F("store_id"))
    sales = base.filter(created_at__gte=start, created_at__lt=end)
    returns = SaleReturn.objects.filter(sale__in=base, created_at__gte=start, created_at__lt=end)
    fields = ("store__currency_symbol", *GROUPS[group])
    rows = {}
    totals = defaultdict(lambda: {"gross": Decimal(0), "refunds": Decimal(0), "count": 0, "methods": []})
    for qs, prefix, amount, key in ((sales, "", "total", "gross"), (returns, "sale__", "refund_amount", "refunds")):
        columns = [prefix + name for name in fields]
        grouped = qs.order_by().values(*columns).annotate(value=Sum(amount), n=Count("pk"))
        for item in grouped:
            symbol, pk, *names = [item[c] for c in columns]
            row = rows.setdefault((symbol, pk), {
                "symbol": symbol, "name": " · ".join(n for n in names if n) or "Unassigned",
                "gross": Decimal(0), "refunds": Decimal(0), "count": 0,
            })
            for target in (row, totals[symbol]):
                target[key] += item["value"]
                if key == "gross":
                    target["count"] += item["n"]
                target["net"] = target["gross"] - target["refunds"]
    payments = Payment.objects.filter(sale__in=sales).order_by().values(
        "sale__store__currency_symbol", "method").annotate(paid=Sum("amount")).order_by("method")
    for entry in payments:
        totals[entry["sale__store__currency_symbol"]]["methods"].append(
            (Payment.Method(entry["method"]).label, entry["paid"]))
    ordered = sorted(rows.values(), key=lambda r: (r["symbol"], -r["net"], r["name"]))
    return {"totals": sorted(totals.items()), "performance": Paginator(ordered, 15).get_page(page)}


def invoice_alerts(business, stores, day):
    if business.pk not in settings.ERP_INVOICE_BUSINESS_IDS:
        return
    ranges = InvoiceSeries.objects.filter(
        Q(scope="taxpayer", store=None, terminal=None) | Q(scope="branch", store_id__in=stores, terminal=None)
        | Q(scope="terminal", store_id__in=stores, terminal__store_id=F("store_id")),
        business_entity=business, document_type="sales_invoice", status__in=("active", "exhausted"),
    ).select_related("store", "terminal").order_by("scope", "store_id", "terminal_id", "status", "-pk")
    # An active replacement supersedes historical exhausted ranges at the same scope.
    seen = set()
    for series in ranges:
        scope = (series.scope, series.store_id, series.terminal_id)
        if series.status == "exhausted" and scope in seen:
            continue
        if series.status == "active" and ((series.effective_from and series.effective_from > day)
                                          or (series.effective_until and series.effective_until < day)):
            continue
        seen.add(scope)
        capacity = series.number_end - series.number_start + 1
        used = capacity - series.numbers_left
        levels = (series.warning_threshold_3, series.warning_threshold_2, series.warning_threshold_1)
        level = next((n for n in levels if used * 100 >= capacity * n), None)
        if level:
            label = series.store.name if series.store_id else "Business-wide"
            if series.terminal_id:
                label += " · " + series.terminal.code
            yield {"label": label, "series": series.pk, "left": series.numbers_left, "level": level,
                   "urgent": level == series.warning_threshold_3}


def report(business, stores, params):
    now = timezone.now()
    day = timezone.localdate(now)
    start = timezone.make_aware(datetime.combine(day, time.min))
    end = timezone.make_aware(datetime.combine(day + timedelta(days=1), time.min))
    shifts = CashierShift.objects.filter(store_id__in=stores, terminal__store_id=F("store_id"))
    late = shifts.filter(active=True, opened_at__lte=now - timedelta(hours=LONG_SHIFT_HOURS))
    closed = shifts.filter(active=None, closed_at__gte=start, closed_at__lt=end)
    alerts = []
    for shift in (late | closed).select_related("store", "terminal", "cashier").order_by("opened_at", "pk"):
        variance = drawers.variance(shift)
        if shift.active or variance:
            alerts.append({"label": f"{shift.store.name} · {shift.terminal.code} · {shift.cashier.username}",
                           "shift": shift, "variance": variance})
    jobs = DrawerPickup.objects.filter(active=True, source__in=shifts, terminal_id=F("source__terminal_id"))
    for job in jobs.select_related("terminal__store", "collector").order_by("pk"):
        alerts.append({"label": f"{job.terminal.store.name} · {job.terminal.code} · {job.collector.username}",
                       "job": job})
    alerts.extend(invoice_alerts(business, stores, day))
    receipts = collections.business_rows(business).filter(shift__store_id__in=stores)
    differences = receipts.filter(received__isnull=False).exclude(received=F("expected"))
    queue = collection_reviews.queues(differences)
    group = params.get("group", "branch")
    pending = receipts.filter(received__isnull=True).count()
    investigate, approve = queue["investigate"].count(), queue["approve"].count()
    return {
        "as_of": now, "day": day, "group": group, "groups": GROUPS.keys(),
        "hours": LONG_SHIFT_HOURS, "alerts": Paginator(alerts, 8).get_page(params.get("alerts")),
        "pending": pending, "investigate": investigate, "approve": approve,
        "alert_count": len(alerts) + pending + investigate + approve,
        **daily_sales(stores, start, end, group, params.get("page")),
    }
