"""Owner's read-only snapshot of cash between drawer release and bank match."""
import csv
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import BigIntegerField, Case, Exists, F, OuterRef, Subquery, Value, When
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.stores.models import Store
from . import collections, deposits, drawers
from .models import CollectionReview, StatementCheck

STAGES = {
    "receipt": "Awaiting receipt",
    "review": "Collection under review",
    "available": "Ready to deposit",
    "pending": "Awaiting bank",
    "difference": "Bank difference",
}


def outstanding(business, branch):
    receipts = collections.business_rows(business)
    available = deposits.available(business)
    slips = deposits.register(business).filter(voided_at=None)
    if branch:
        receipts = receipts.filter(shift__store_id=branch)
        available = available.filter(shift__store_id=branch)
        slips = slips.filter(store_id=branch)

    def collection_rows(rows, stage, amount):
        return rows.order_by().values(
            number=F("pk"), location=F("shift__store_id"), stage=Value(stage),
            recorded=Coalesce("pickup__completed_at", "shift__closed_at"),
            operator=F("recipient__username"), identifier=F("shift__terminal__code"),
            principal=F(amount), compared=F("received"), source_shift=F("shift_id"),
            kind=Case(When(pickup=None, then=Value("Shift close")),
                      When(pickup__standalone=True, then=Value("Standalone")), default=Value("Mid-shift")),
        )

    def bank_rows(rows, stage):
        return rows.order_by().values(
            number=F("pk"), location=F("store_id"), stage=Value(stage),
            recorded=F("created_at"), operator=F("recorded_by__username"),
            identifier=F("reference"), principal=F("amount"),
            compared=Subquery(checks.order_by("-pk").values("credited")[:1]),
            source_shift=Value(None, output_field=BigIntegerField()), kind=Value("Deposit"),
        )

    approved = CollectionReview.objects.filter(collection_id=OuterRef("pk"), approved=True)
    unresolved = receipts.filter(~Exists(approved), received__isnull=False).exclude(received=F("expected"))
    checks = StatementCheck.objects.filter(deposit_id=OuterRef("pk"))
    unmatched = slips.filter(~Exists(checks.filter(credited=OuterRef("amount"))))
    # One statement so a collection allocated concurrently cannot appear alongside its deposit.
    return collection_rows(receipts.filter(received=None), "receipt", "expected").union(
        collection_rows(unresolved, "review", "expected"),
        collection_rows(available, "available", "depositable"),
        bank_rows(unmatched.filter(~Exists(checks)), "pending"),
        bank_rows(unmatched.filter(Exists(checks)), "difference"),
        all=True,
    ).order_by("recorded", "stage", "number")


def destination(item):
    stage = item["stage"]
    if stage == "receipt":
        return reverse("sales:cash_collections") + "?status=pending"
    if stage == "review":
        return reverse("sales:collection_reviews") + f'?collection={item["number"]}'
    return reverse("sales:cash_deposits") + f'?status={stage}&branch={item["location"]}'


def safe_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def export(rows):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="outstanding-cash.csv"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(["Branch", "Code", "Status", "Source", "ID", "Terminal or slip", "Shift",
                     "Recipient or recorder", "Recorded locally", "Days", "Currency", "Amount",
                     "Received or credited", "Difference"])
    for row in rows:
        store = row["store"]
        writer.writerow(map(safe_cell, [
            store.name, store.code, row["label"], row["kind"], row["number"], row["identifier"],
            row["source_shift"], row["operator"], timezone.localtime(row["recorded"]).isoformat(),
            row["days"], store.currency_symbol, row["principal"], row["compared"], row["delta"],
        ]))
    return response


@login_required
@never_cache
@require_GET
def report(request):
    _, business = drawers.context(request)
    branches = {s.pk: s for s in Store.objects.filter(business_entity=business).order_by("name", "pk")}
    query = request.GET
    branch = query.get("branch", "")
    status = query.get("status", "")
    if (set(query) - {"branch", "status", "page", "format"}
            or any(len(values) != 1 for _, values in query.lists())
            or (branch and branch not in {str(pk) for pk in branches})
            or (status and status not in STAGES) or query.get("format", "") not in ("", "csv")):
        raise PermissionDenied
    now = timezone.now()
    today = timezone.localdate(now)
    groups = {key: {"label": label, "count": 0, "totals": {}} for key, label in STAGES.items()}
    rows = []
    for row in outstanding(business, branch).iterator():
        stage = row["stage"]
        store = branches[row["location"]]
        group = groups[stage]
        group["count"] += 1
        totals = group["totals"]
        symbol = store.currency_symbol
        totals[symbol] = totals.get(symbol, Decimal("0")) + row["principal"]
        if status and status != stage:
            continue
        delta = row["compared"] - row["principal"] if stage in ("review", "difference") else None
        if stage == "available":
            row["compared"] = None
        row.update(label=STAGES[stage], store=store, delta=delta,
                   days=(today - timezone.localdate(row["recorded"])).days)
        rows.append(row)
    if query.get("format") == "csv":
        return export(rows)
    page = Paginator(rows, 25).get_page(query.get("page"))
    for row in page:
        row["url"] = destination(row)
    return render(request, "sales/outstanding.html", {
        "title": "Outstanding cash", "business": business, "branches": branches.values(),
        "branch": branch, "status": status, "groups": groups, "page": page, "now": now,
    })
