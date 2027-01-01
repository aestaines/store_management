"""Kitchen timing by local payment hour, with one observation per ticket."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, F, Max
from django.utils.timezone import localtime, now

from apps.sales.kitchen import remaining
from apps.sales.models import Sale


def minutes(duration, count=1):
    if not count:
        return None
    return round(Decimal(str(duration.total_seconds())) / (60 * count), 2)


@dataclass
class Hour:
    orders: int = 0
    completed: int = 0
    claimed: int = 0
    delayed: int = 0
    prep: timedelta = timedelta()
    wait: timedelta = timedelta()

    def record(self, paid, ready, claimed, delayed):
        self.orders += 1
        self.delayed += int(delayed)
        if ready:
            self.completed += 1
            self.prep += ready - paid
        if claimed:
            self.claimed += 1
            self.wait += claimed - paid


def performance(sales, target, delayed_only):
    from .registry import ReportData

    snapshot = now()
    tickets = remaining().filter(
        sale__in=sales.exclude(status=Sale.Status.RETURNED), sale__kitchen_ticket__isnull=False,
    ).values(
        number=F("sale__kitchen_ticket__pk"), paid=F("sale__created_at"),
        claimed=F("sale__kitchen_ticket__claimed_at"),
    ).annotate(lines=Count("pk"), done=Count("prepared_at"), last_done=Max("prepared_at")).order_by("paid", "number")
    hours = defaultdict(Hour)
    total = Hour()
    rows = []
    for ticket in tickets.iterator():
        paid = ticket["paid"]
        local = localtime(paid)
        ready = ticket["last_done"] if ticket["done"] == ticket["lines"] else None
        claimed = ticket["claimed"]
        elapsed = (ready or snapshot) - paid
        delayed = elapsed > timedelta(minutes=target)
        for bucket in (total, hours[local.hour]):
            bucket.record(paid, ready, claimed, delayed)
        if delayed_only and delayed:
            status = "Claimed" if claimed else "Ready" if ready else "Preparing" if ticket["done"] else "Waiting"
            rows.append([f"K{ticket['number']:03d}", local.strftime("%Y-%m-%d %H:%M"), status,
                         f"{ticket['done']}/{ticket['lines']}", minutes(elapsed),
                         minutes(claimed - paid) if claimed else None])

    note = (f"Orders paid in this period. Delayed means more than {target} min from payment to ready "
            "or still unfinished past that target. Returned lines are excluded. "
            "Preparation ends when the last item is checked. Customer wait ends at pickup.")
    if delayed_only:
        rows.sort(key=lambda row: (row[2] in ("Ready", "Claimed"), -row[4]))
        return ReportData(["Ticket", "Paid", "Status", "Lines done", "Prep / elapsed (min)", "Wait (min)"],
                          rows, summary=[("Delayed orders", total.delayed),
                                         ("Still preparing or waiting", sum(r[2] in ("Preparing", "Waiting") for r in rows))],
                          note=note)
    peak = max((h.orders for h in hours.values()), default=0)
    peaks = [f"{hour:02d}:00" for hour, h in sorted(hours.items()) if h.orders == peak]
    for hour, h in sorted(hours.items()):
        rows.append([f"{hour:02d}:00", h.orders, h.orders - h.completed, h.completed, h.claimed, h.delayed,
                     minutes(h.prep, h.completed), minutes(h.wait, h.claimed)])
    return ReportData(
        ["Paid hour", "Orders", "In progress", "Completed", "Claimed", "Delayed", "Avg prep (min)", "Avg wait (min)"],
        rows, summary=[("Orders", total.orders), ("Completed incl. claimed", total.completed),
                       ("Claimed", total.claimed), ("Delayed", total.delayed),
                       ("Avg prep (min)", minutes(total.prep, total.completed)),
                       ("Avg customer wait (min)", minutes(total.wait, total.claimed)),
                       ("Peak hours", ", ".join(peaks) or "—"), ("Orders per peak hour", peak)],
        chart={"labels": [r[0] for r in rows], "values": [r[1] for r in rows], "label": "Orders"},
        note=note + " Averages include only completed orders for prep and claimed orders for wait.")
