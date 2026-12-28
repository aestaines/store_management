"""Business owner visibility without a terminal lease or operational branch switch."""
from datetime import datetime, time
from decimal import Decimal
from uuid import uuid4

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.audit_logs import services as audit
from apps.core import store_pos
from apps.core.entitlements import module_status
from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import BusinessEntity, POSTerminal, Store
from .models import CashierShift, ShiftEvent, ShiftPolicy
from .shifts import handover, reading, reconciling


def can_monitor(actor, business):
    return (store_pos.ready() and actor.is_active and not actor.is_staff and not actor.is_superuser
            and business.primary_owner_id == actor.pk
            and module_status(business_id=business.pk, key=store_pos.POS).entitled)


def context(request, lock=False):
    workspace = current_workspace(request.user, request.session)
    if not workspace:
        raise PermissionDenied
    entities = BusinessEntity.objects.select_for_update() if lock else BusinessEntity.objects
    business = entities.filter(pk=workspace.business_id, primary_owner=request.user).first()
    if not business or not can_monitor(request.user, business):
        raise PermissionDenied
    return workspace, business


@login_required
@never_cache
@require_GET
def monitor(request):
    scope, business = context(request)
    if set(request.GET) - {"branch", "page"} or any(len(request.GET.getlist(k)) != 1 for k in request.GET):
        raise PermissionDenied
    branches = list(Store.objects.filter(business_entity=business).order_by("name", "pk"))
    selected = request.GET.get("branch", "")
    if selected and selected not in {str(row.pk) for row in branches}:
        raise PermissionDenied
    terminals = POSTerminal.objects.filter(store__business_entity=business).select_related("store")
    if selected:
        terminals = terminals.filter(store_id=selected)
    page = Paginator(terminals.order_by("store__name", "code", "pk"), 20).get_page(request.GET.get("page"))
    enabled = ShiftPolicy.objects.filter(business=business, enabled=True).exists()
    rows = []
    for terminal in page:
        recent = list(CashierShift.objects.filter(terminal=terminal, store_id=terminal.store_id)
                      .select_related("cashier", "closed_by").order_by("-pk")[:5])
        last = recent[0] if recent else None
        row = {"terminal": terminal, "history": recent, "last": last, "state": "No shift yet"}
        if last and last.active:
            totals = reading(last)
            row.update(state="Reconciling" if reconciling(last) else "Open", balance=totals["Expected cash"], totals=totals)
        elif last:
            row["variance"] = variance(last)
            transfer = handover(last)
            row.update(state="Awaiting handover" if transfer["balance"] is not None else "Count required",
                       balance=transfer["balance"])
            if transfer["pending"]:
                row.update(state="Review count", pending=last.events.filter(operation="recount").latest("pk"))
        from .pickups import live
        job = live(terminal)
        if job:
            row["state"] = "Collection in progress" if job.accepted_at else "Collection requested"
        rows.append(row)
    events = ShiftEvent.objects.filter(shift__store__business_entity=business,
                                       shift__terminal__store_id=F("shift__store_id"))
    if selected:
        events = events.filter(shift__store_id=selected)
    events = list(events.select_related("actor", "shift__terminal", "shift__store").order_by("-pk")[:25])
    for event in events:
        event.display = event.operation.replace("_", " ").capitalize()
    from .drawer_limits import alerts
    return render(request, "sales/cash_drawers.html", {
        "drawer_alerts": alerts(business, selected),
        "title": "Cash Drawers", "business": business, "revision": scope.revision, "tracking": enabled,
        "branches": branches, "selected": selected, "rows": rows, "page": page, "as_of": timezone.now(),
        "events": events,
    })


@login_required
@never_cache
@require_POST
@transaction.atomic
def review(request):
    scope, business = context(request, lock=True)
    fields = {"revision", "event", "decision", "note"}
    if (request.GET or set(request.POST) - fields - {"csrfmiddlewaretoken"}
            or any(len(request.POST.getlist(k)) != 1 for k in fields)
            or request.POST["revision"] != scope.revision or request.POST["decision"] not in ("accept", "recount")
            or not request.POST["note"].strip() or len(request.POST["note"]) > 240
            or not request.POST["event"].isascii() or not request.POST["event"].isdigit()
            or len(request.POST["event"]) > 18):
        raise PermissionDenied
    event = get_object_or_404(ShiftEvent.objects.select_related("shift"), pk=request.POST["event"],
                              operation="recount", shift__store__business_entity=business)
    terminal = get_object_or_404(POSTerminal.objects.select_for_update(), pk=event.shift.terminal_id,
                                 store_id=event.shift.store_id, store__business_entity=business)
    last = CashierShift.objects.filter(terminal=terminal, store_id=terminal.store_id).order_by("-pk").first()
    if (not last or last.active or last.pk != event.shift_id
            or handover(last)["reference"] != f"{last.pk}-{event.pk}"):
        raise PermissionDenied
    amount = event.amount if request.POST["decision"] == "accept" else Decimal(handover(last)["balance"])
    entry = ShiftEvent.objects.create(shift=last, actor=request.user, operation="verified", key=uuid4(),
                                      amount=amount, note=request.POST["note"].strip())
    audit.record(audit.Action.OTHER, "pos_shifts", request=request, instance=entry,
                 message="Drawer count reviewed", new={"report": event.pk, "decision": request.POST["decision"]})
    return redirect("sales:cash_drawers")


def variance(shift):
    value = shift.summary.get("Variance")
    return Decimal(value) if value is not None else None


class HistoryFilters(forms.Form):
    cashier = forms.CharField(required=False, max_length=150, widget=forms.TextInput(attrs={"class": "form-control"}))
    start = forms.DateField(required=False, label="Closed from", widget=forms.DateInput(
        attrs={"class": "form-control", "type": "date"}, format="%Y-%m-%d"))
    end = forms.DateField(required=False, label="Closed through", widget=forms.DateInput(
        attrs={"class": "form-control", "type": "date"}, format="%Y-%m-%d"))

    def clean(self):
        values = super().clean()
        if values.get("start") and values.get("end") and values["start"] > values["end"]:
            raise forms.ValidationError("The end date must be on or after the start date.")
        return values


@login_required
@never_cache
@require_GET
def history(request, pk):
    _, business = context(request)
    terminal = get_object_or_404(POSTerminal.objects.select_related("store"), pk=pk,
                                 store__business_entity=business)
    form = HistoryFilters(request.GET)
    if set(request.GET) - set(form.fields) - {"page"} or any(len(v) != 1 for _, v in request.GET.lists()):
        raise PermissionDenied
    page = None
    if form.is_valid():
        values = form.cleaned_data
        shifts = CashierShift.objects.filter(terminal=terminal, store=terminal.store, active=None,
                                              closed_at__isnull=False)
        if values["cashier"]:
            shifts = shifts.filter(cashier__username__icontains=values["cashier"])
        # Convert local boundaries once. MariaDB may have no named time zone tables.
        if values["start"]:
            start = timezone.make_aware(datetime.combine(values["start"], time.min))
            shifts = shifts.filter(closed_at__gte=start)
        if values["end"]:
            end = timezone.make_aware(datetime.combine(values["end"], time.max))
            shifts = shifts.filter(closed_at__lte=end)
        shifts = shifts.select_related("cashier", "closed_by").order_by("-closed_at", "-pk")
        page = Paginator(shifts, 20).get_page(request.GET.get("page"))
        for shift in page:
            shift.expected = shift.summary.get("Expected cash")
            shift.variance = variance(shift)
            if shift.counted is not None and shift.retained is not None:
                shift.collected = shift.counted - shift.retained
    return render(request, "sales/drawer_history.html", {
        "title": "Reconciliation history", "terminal": terminal, "business": business,
        "form": form, "page": page,
    })
