"""Advisory drawer alerts. No checkout writes, reservations or notification history."""
from collections import defaultdict
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Subquery, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.audit_logs import services as audit
from apps.stores.models import POSTerminal, Store
from . import drawers, shifts
from .models import CashierShift, DrawerLimit, DrawerPickup, Payment, ShiftEvent, ShiftPolicy


class LimitForm(forms.ModelForm):
    class Meta:
        model = DrawerLimit
        fields = ["enabled", "notify", "collect", "urgent"]
        labels = {"enabled": "Enable cash alerts", "notify": "Notify owner",
                  "collect": "Recommend collection", "urgent": "Urgent collection"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for key, field in self.fields.items():
            if key != "enabled":
                field.widget.attrs.update({"class": "form-control", "min": "0.01", "placeholder": "0.00"})

    def clean(self):
        data = super().clean()
        if all(k in data for k in ("notify", "collect", "urgent")):
            if not 0 < data["notify"] < data["collect"] < data["urgent"]:
                raise forms.ValidationError("Enter three positive amounts in increasing order.")
        return data


def values(limit):
    return {k: str(getattr(limit, k)) for k in LimitForm.Meta.fields}


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def configure(request, pk):
    write = request.method == "POST"
    scope, business = drawers.context(request, lock=write)
    terminals = POSTerminal.objects.filter(store__business_entity=business).select_related("store")
    terminal = get_object_or_404(terminals.select_for_update() if write else terminals, pk=pk)
    limit = DrawerLimit.objects.filter(business=business, terminal=terminal).first()
    version = limit.version if limit else 0
    before = values(limit) if limit else {}
    if write:
        data = request.POST
        allowed = {"csrfmiddlewaretoken", "version", "revision", *LimitForm.Meta.fields}
        if (request.GET or request.FILES or set(data) - allowed or data.get("revision") != scope.revision
                or any(len(v) != 1 for _, v in data.lists()) or data.get("enabled") not in (None, "on")):
            raise PermissionDenied
        if data.get("version") != str(version):
            return HttpResponse("Cash limits changed. Reload before saving.", status=409)
    form = LimitForm(request.POST if write else None, instance=limit)
    if write and form.is_valid():
        row = form.save(commit=False)
        row.business, row.terminal, row.version = business, terminal, version + 1
        row.save()
        audit.record(audit.Action.CONFIG, "pos_drawer_limits", request=request, instance=terminal,
                     old=before, new=values(row), message="Updated drawer alerts")
        messages.success(request, f"Cash alerts {'enabled' if row.enabled else 'disabled'} for {terminal.code}.")
        return redirect("sales:cash_drawers")
    return render(request, "sales/drawer_limits.html", {
        "title": "Cash limits", "terminal": terminal, "form": form, "version": version,
        "revision": scope.revision,
    }, status=400 if write else 200)


def alerts(business, branch=""):
    rules = DrawerLimit.objects.filter(business=business, enabled=True,
                                        terminal__store__business_entity=business)
    if branch:
        rules = rules.filter(terminal__store_id=branch)
    limits = {rule.terminal_id: rule for rule in rules}
    if not limits or not ShiftPolicy.objects.filter(business=business, enabled=True).exists():
        return []

    # Use the latest shift per drawer, including any subsequent retained-cash adjustments.
    latest = CashierShift.objects.filter(terminal_id=OuterRef("terminal_id"),
                                         store_id=OuterRef("store_id")).order_by("-pk")
    events = ShiftEvent.objects.filter(shift=OuterRef("pk")).order_by("-pk")
    pickup = DrawerPickup.objects.filter(terminal_id=OuterRef("terminal_id"), active=True)
    rows = list(CashierShift.objects.filter(
        terminal_id__in=limits, store__business_entity=business, terminal__store_id=F("store_id"),
        pk=Subquery(latest.values("pk")[:1]),
    ).select_related("terminal", "store").annotate(
        adjusted=Subquery(events.filter(operation__in=("verified", "retained")).values("amount")[:1]),
        collecting=Exists(pickup),
    ))
    active = [s.pk for s in rows if s.active]
    payments = Payment.objects.filter(method="cash", sale__shift_id__in=active,
                                      sale__store_id=F("sale__shift__store_id"),
                                      sale__cashier_id=F("sale__shift__cashier_id"),
                                      sale__terminal_id=F("sale__shift__terminal_id"))
    cash = dict(payments.order_by().values("sale__shift_id").annotate(total=Sum("amount"))
                .values_list("sale__shift_id", "total"))
    movements = defaultdict(dict)
    for event in ShiftEvent.objects.filter(shift_id__in=active).values("shift_id", "operation").annotate(total=Sum("amount")):
        movements[event["shift_id"]][event["operation"]] = event["total"]

    results = []
    for row in rows:
        rule = limits[row.terminal_id]
        balance = row.adjusted if row.adjusted is not None else row.retained
        if row.active:
            summary = shifts.cash_summary(row.opening, {"cash": cash.get(row.pk, 0)}, movements[row.pk])
            balance = Decimal(summary["Expected cash"])
        if balance is None or balance < rule.notify:
            continue
        level = 3 if balance >= rule.urgent else 2 if balance >= rule.collect else 1
        results.append({"shift": row, "balance": balance, "level": level,
                        "label": ("Notify owner", "Collection recommended", "Urgent collection")[level - 1]})
    return sorted(results, key=lambda item: (-item["level"], item["shift"].terminal_id))


@login_required
@never_cache
@require_GET
def refresh(request):
    scope, business = drawers.context(request)
    branch = request.GET.get("branch", "")
    if (set(request.GET) != {"branch"} or len(request.GET.getlist("branch")) != 1
            or request.headers.get("X-Workspace-Revision") != scope.revision
            or branch and branch not in {str(pk) for pk in Store.objects.filter(
                business_entity=business).values_list("pk", flat=True)}):
        raise PermissionDenied
    return render(request, "sales/_drawer_alert_rows.html", {
        "drawer_alerts": alerts(business, branch), "as_of": timezone.now(),
    })
