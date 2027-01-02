"""Read-only, branch-scoped personal delivery history and custody balances."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.core.paginator import Paginator
from django.db.models import DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import DriverCashCollection, DriverCashRemittance
from .services import search_seller_orders, seller_orders


def selected_day(raw):
    if raw:
        try:
            day = date.fromisoformat(raw)
            if raw == day.isoformat() and 1900 <= day.year < 9999:
                return day
        except (TypeError, ValueError):
            pass
    return timezone.localdate()


def activity_on(day):
    """Use application-local midnight, not database/server calendar dates."""
    zone = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(day, time.min), zone)
    end = timezone.make_aware(datetime.combine(day + timedelta(days=1), time.min), zone)
    activity = Q()
    for field in ("driver_assigned_at", "driver_started_at", "handed_over_at"):
        activity |= Q(**{f"{field}__gte": start, f"{field}__lt": end})
    # Legacy data sometimes lacks recorded assignment/start/handover timestamps.
    activity |= Q(driver_assigned_at__isnull=True, driver_started_at__isnull=True,
                  handed_over_at__isnull=True, created_at__gte=start, created_at__lt=end)
    return activity


def own_orders(scope, actor_id, query):
    return search_seller_orders(
        seller_orders(scope).filter(method="delivery", driver_id=actor_id), query)


def with_cash(rows, actor_id):
    # One scalar amount per order; avoid multiplying the reported amount by
    # the number of partial remittances. Never project another driver's ledger.
    money = DecimalField(max_digits=24, decimal_places=2)
    reported = DriverCashCollection.objects.filter(order_id=OuterRef("pk"), driver_id=actor_id).values("amount")
    received = DriverCashRemittance.objects.filter(
        collection__order_id=OuterRef("pk"), collection__driver_id=actor_id
    ).order_by().values("collection__order_id").annotate(total=Sum("amount")).values("total")
    return rows.annotate(
        cash_reported=Coalesce(Subquery(reported, output_field=money), Value(Decimal("0.00"), output_field=money)),
        cash_received=Coalesce(Subquery(received, output_field=money), Value(Decimal("0.00"), output_field=money)),
    )


def summary(rows, actor_id):
    """Current custody totals for all matching orders, not only the displayed page."""
    collections = DriverCashCollection.objects.filter(order__in=rows.values("pk"), driver_id=actor_id)
    reported = collections.order_by().values("order__currency").annotate(total=Sum("amount"))
    received = DriverCashRemittance.objects.filter(collection__in=collections).order_by().values(
        "collection__order__currency").annotate(total=Sum("amount"))
    remitted = {row["collection__order__currency"]: row["total"] for row in received}
    return [{"currency": row["order__currency"], "reported": row["total"],
             "received": remitted.get(row["order__currency"], Decimal("0.00")),
             "outstanding": row["total"] - remitted.get(row["order__currency"], Decimal("0.00"))}
            for row in reported]


def cash_status(order):
    if order.cash_reported:
        if order.cash_outstanding:
            return ("Partial remittance" if order.cash_received else "To remit", "warning")
        return "Fully surrendered", "success"
    payment = getattr(order, "payment_arrangement", None)
    if order.status in ("cancelled", "rejected"):
        return "No cash due", "secondary"
    if not payment:
        return "No payment record", "secondary"
    if payment.method != "cod":
        return "No driver cash required", "secondary"
    if payment.status in ("collected", "verified"):
        return "Payment recorded separately", "success"
    if order.handed_over_at:
        return "Report actual collection", "warning"
    if order.status == "completed":
        return "Review payment record", "secondary"
    return "Collect on delivery", "secondary"


def listing(own, actor_id, day, cash_only, page_size, page_number):
    all_cash = with_cash(own, actor_id)
    pending = all_cash.filter(cash_reported__gt=F("cash_received"))
    # A remittance can be pending from an earlier day; do not date-limit it.
    rows = pending if cash_only else all_cash.filter(activity_on(day))
    rows = rows.select_related("payment_arrangement", "driver_cash").order_by(
        "-handed_over_at", "-driver_started_at", "-driver_assigned_at", "-created_at", "-pk")
    page = Paginator(rows, page_size).get_page(page_number)

    receipts = DriverCashRemittance.objects.filter(collection__order_id__in=[o.pk for o in page],
        collection__driver_id=actor_id).select_related("received_by", "collection").order_by("received_at", "pk")
    by_order = {}
    for receipt in receipts:
        by_order.setdefault(receipt.collection.order_id, []).append(receipt)
    for order in page:
        order.cash_outstanding = order.cash_reported - order.cash_received
        order.cash_label, order.cash_colour = cash_status(order)
        order.cash_receipts = by_order.get(order.pk, [])
    return {"page": page, "mine_summary": summary(rows, actor_id),
            "mine_pending_count": pending.count()}
