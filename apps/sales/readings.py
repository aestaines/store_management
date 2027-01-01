"""Owner-only operational reports. A Z closes tracked shifts, never the physical drawer."""
from collections import defaultdict
from decimal import Decimal
from itertools import groupby
from operator import itemgetter

from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Max, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.audit_logs import services as audit
from apps.stores.models import POSTerminal
from .drawers import context
from .models import DrawerPickup, CashierShift, Payment, Sale, ShiftEvent, TerminalReading
from .shifts import handover, reconciling

SALT = "sales.terminal.readings"
ZERO = Decimal("0.00")


def local(value):
    return timezone.localtime(value).strftime("%Y-%m-%d %H:%M:%S") if value else ""


def snapshot(business, terminal, shifts, pickups=()):
    ids = [s.pk for s in shifts]
    sales = Sale.objects.filter(shift_id__in=ids, store_id=terminal.store_id, terminal=terminal,
                                warehouse__store_id=terminal.store_id, cashier_id=F("shift__cashier_id"))
    # Stream one left join so unpaid sales remain visible and split payments
    # contribute only once to gross sales. Compare applied amounts, never tender.
    lines = sales.order_by("pk").values_list("pk", "shift_id", "total", "payments__method", "payments__amount",
                                                "credit_receivable__amount")
    paid = defaultdict(Decimal)
    sales_by_shift = defaultdict(Decimal)
    count = discrepancies = 0
    credit_sales = ZERO
    for _, entries in groupby(lines.iterator(), key=itemgetter(0)):
        applied = ZERO
        for _, shift_id, sale_total, method, amount, credit_amount in entries:
            if amount is not None:
                paid[method] += amount
                applied += amount
        count += 1
        sales_by_shift[shift_id] += sale_total
        if credit_amount is not None:
            credit_sales += credit_amount
            if applied != ZERO or credit_amount != sale_total:
                discrepancies += 1
        elif applied != sale_total:
            discrepancies += 1
    flows = defaultdict(Decimal)
    changes = ShiftEvent.objects.filter(shift_id__in=ids, operation__in=("cash_in", "cash_out", "cash_refund"))
    for operation, amount in changes.values_list("operation").annotate(total=Sum("amount")):
        flows[operation] = amount
    rows = []
    short = over = collected = ZERO
    for shift in shifts:
        variance = Decimal(shift.summary.get("Variance", "0"))
        short += max(-variance, ZERO)
        over += max(variance, ZERO)
        if shift.retained is not None and shift.counted is not None:
            collected += shift.counted - shift.retained
        rows.append({"id": shift.pk, "cashier": shift.cashier.username, "start": local(shift.opened_at),
                     "end": local(shift.closed_at), "sales": str(sales_by_shift[shift.pk]),
                     "variance": str(variance) if shift.closed_at else None,
                     "opening": str(shift.opening), "retained": str(shift.retained) if shift.retained is not None else None})
    extra = []
    for job in pickups:
        delta = job.counted - job.expected
        short += max(-delta, ZERO)
        over += max(delta, ZERO)
        extra.append({"id": job.pk, "time": local(job.completed_at), "collector": job.collector.username,
                      "kind": "Standalone" if job.standalone else "Mid-shift", "amount": str(job.amount),
                      "variance": str(delta), "remaining": str(job.remaining)})
    start = min([s.opened_at for s in shifts] + [job.completed_at for job in pickups])
    end = max([s.closed_at for s in shifts if s.closed_at] + [job.completed_at for job in pickups], default=None)
    last = shifts[-1] if shifts else None
    block = ""
    if any(s.active or not s.closed_at for s in shifts):
        end = None
        block = "Finish reconciliation before closing the period." if reconciling(last) else "Close all active shifts first."
    elif handover(last)["pending"]:
        block = "Review the pending drawer count before closing the period."
    if DrawerPickup.objects.filter(terminal=terminal, active=True).exists():
        block = "Finish or cancel the current cash collection first."
    total = sum(sales_by_shift.values(), ZERO)
    if discrepancies:
        noun = "sale" if discrepancies == 1 else "sales"
        block = f"Review {discrepancies} {noun} with payment discrepancies before closing."
    return {
        "business": business.business_name, "code": business.code, "branch": terminal.store.name,
        "terminal": terminal.name, "terminal_code": terminal.code, "currency": terminal.store.currency_symbol,
        "start": local(start), "end": local(end), "pickups": extra,
        "pickup_total": str(sum((job.amount for job in pickups), ZERO)), "count": count, "discrepancies": discrepancies, "rows": rows,
        "payments": {str(Payment.Method(k).label): str(v) for k, v in sorted(paid.items())},
        "sales": str(total), "credit_sales": str(credit_sales), "cash": str(paid["cash"]), "refunds": str(flows["cash_refund"]),
        "net_cash": str(paid["cash"] - flows["cash_refund"]),
        "cash_in": str(flows["cash_in"]), "cash_out": str(flows["cash_out"]),
        "collected": str(collected), "short": str(short), "over": str(over), "variance": str(over - short),
        "legacy": any(s.closed_at and s.retained is None for s in shifts), "block": block,
    }


def token(scope, terminal, data):
    return signing.Signer(salt=SALT).signature(signing.JSONSerializer().dumps(
        [scope.revision, terminal.pk, terminal.store_id, data]))


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def terminal(request, pk):
    write = request.method == "POST"
    scope, business = context(request, lock=write)
    terminals = POSTerminal.objects.select_related("store").filter(store__business_entity=business)
    if write:
        terminals = terminals.select_for_update()
    till = get_object_or_404(terminals, pk=pk)
    pending = CashierShift.objects.filter(terminal=till, store=till.store, z_reading__isnull=True)
    if write:
        pending = pending.select_for_update()
    shifts = list(pending.select_related("cashier").order_by("pk"))
    unreported = DrawerPickup.objects.filter(terminal=till, source__store=till.store, source__terminal=till,
                                             completed_at__isnull=False, z_reading=None)
    if write:
        unreported = unreported.select_for_update()
    pickups = list(unreported.select_related("collector").order_by("pk"))
    data = snapshot(business, till, shifts, pickups) if shifts or pickups else None
    signature = token(scope, till, data)
    previous = TerminalReading.objects.filter(terminal=till, business=business, store=till.store)
    if write:
        fields = {"revision", "snapshot", "kind"}
        if (request.GET or request.FILES or set(request.POST) - fields - {"csrfmiddlewaretoken", "confirm"}
                or any(len(request.POST.getlist(k)) != 1 for k in fields)
                or request.POST["revision"] != scope.revision or request.POST["kind"] not in ("X", "Z")):
            raise PermissionDenied
        kind = request.POST["kind"]
        if kind == "Z" and request.POST.getlist("confirm") != ["yes"]:
            raise PermissionDenied
        if not data or (kind == "Z" and (data["block"] or request.POST["snapshot"] != signature)):
            return HttpResponse("This period changed or is unavailable. Refresh the readings and review again.", status=409)
        sequence = (TerminalReading.objects.filter(terminal=till, kind=kind).aggregate(n=Max("sequence"))["n"] or 0) + 1
        data["operator"] = request.user.username
        report = TerminalReading.objects.create(terminal=till, business=business, store=till.store,
                                                operator=request.user, kind=kind, sequence=sequence, snapshot=data)
        if kind == "Z":
            if unreported.filter(pk__in=[job.pk for job in pickups]).update(z_reading=report) != len(pickups):
                raise PermissionDenied
            if pending.filter(pk__in=[row.pk for row in shifts]).update(z_reading=report) != len(shifts):
                raise PermissionDenied
        audit.record(audit.Action.OTHER, "pos_readings", request=request, instance=report,
                     message=f"Terminal {kind}-reading", new={"terminal": pk, "sequence": sequence, "shifts": len(shifts)})
        return redirect("sales:reading_copy", pk=report.pk)
    page = Paginator(previous.order_by("-pk"), 20).get_page(request.GET.get("page"))
    return render(request, "sales/readings.html", {"title": "Terminal readings", "terminal": till,
                  "data": data, "signature": signature, "revision": scope.revision, "history": page})


@login_required
@never_cache
@require_GET
def copy(request, pk):
    _, business = context(request)
    report = get_object_or_404(TerminalReading, pk=pk, business=business, store__business_entity=business,
                               terminal__store_id=F("store_id"))
    return render(request, "sales/readings.html", {"title": f"{report.kind}-reading",
                  "terminal": report.terminal, "report": report, "data": report.snapshot})
