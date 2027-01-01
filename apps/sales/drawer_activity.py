"""Read-only shift and drawer activity within the selected business workspace."""
from datetime import datetime, time

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import F
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.core import store_pos
from apps.core.action_registry import action_for
from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import BusinessEntity, POSTerminal, Store
from . import drawers
from .models import CashierShift, ShiftEvent

BRANCH = action_for(store_pos.POS, "terminal", "branch_history")
OWN = action_for(store_pos.POS, "terminal", "shift_read")
ACTIVITIES = {
    "shift_open": "Shift opened", "cash_in": "Cash in", "cash_out": "Cash out",
    "cash_refund": "Cash refund", "pickup": "Mid-shift collection", "retained": "Balance after collection",
    "begin_close": "Reconciliation started", "cancel_close": "Reconciliation cancelled",
    "shift_close": "Shift closed", "recount": "Recount requested", "verified": "Count verified",
}


def access(user, scope):
    if not (scope and scope.branch_id and store_pos.ready() and store_pos.synchronized()):
        return None
    if store_pos.permitted(user, scope, (BRANCH,)):
        return "branch"
    if store_pos.permitted(user, scope, (store_pos.OPEN, OWN)):
        return "own"
    return None


class Filters(drawers.HistoryFilters):
    terminal = forms.ChoiceField(required=False)
    shift = forms.IntegerField(required=False, label="Shift #", min_value=1, max_value=2**63 - 1)
    activity = forms.ChoiceField(required=False, choices=[("", "All activities"), *ACTIVITIES.items()])
    operator = forms.CharField(required=False, max_length=150)
    status = forms.ChoiceField(required=False, choices=[("", "All shifts"), ("open", "Open"), ("closed", "Closed")])
    size = forms.ChoiceField(required=False, label="Rows", choices=[(str(n), n) for n in (10, 25, 50, 100)])

    def __init__(self, data, terminals, events, personal):
        super().__init__(data)
        if events:
            del self.fields["status"]
        else:
            del self.fields["activity"], self.fields["operator"]
        if personal:
            self.fields.pop("operator", None)
            del self.fields["cashier"]
        self.fields["start"].label = "Event from" if events else "Opened from"
        self.fields["end"].label = "Event through" if events else "Opened through"
        self.fields["terminal"].choices = [("", "All terminals")] + [
            (str(t.pk), f"{t.store.name} · {t.code} — {t.name}") for t in terminals]
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-select" if isinstance(field.widget, forms.Select) else "form-control"


def listing(request, business, branches, selected, mode, events, embedded=False):
    branch_ids = {str(branch.pk) for branch in branches}
    if selected and selected not in branch_ids:
        raise PermissionDenied
    stores = [selected] if selected else branch_ids
    terminals = POSTerminal.objects.filter(store_id__in=stores, store__business_entity=business).select_related(
        "store").order_by("store__name", "code", "pk")
    form = Filters(request.GET, terminals, events, mode == "own")
    allowed = set(form.fields) | {"branch", "p" if not embedded else "event_page"}
    allowed.add("page" if embedded else "tab")
    if set(request.GET) - allowed or any(len(v) != 1 for _, v in request.GET.lists()):
        raise PermissionDenied
    page = None
    if form.is_valid():
        data = form.cleaned_data
        shifts = CashierShift.objects.filter(store_id__in=stores, store__business_entity=business,
                                              terminal__store_id=F("store_id"))
        if mode == "own":
            shifts = shifts.filter(cashier=request.user)
        if data["terminal"]:
            shifts = shifts.filter(terminal_id=data["terminal"])
        if data["shift"]:
            shifts = shifts.filter(pk=data["shift"])
        if data.get("cashier"):
            shifts = shifts.filter(cashier__username__icontains=data["cashier"])
        if events:
            rows = ShiftEvent.objects.filter(shift__in=shifts).select_related(
                "shift__terminal", "shift__store", "shift__cashier", "actor")
            if mode == "own":
                rows = rows.filter(actor=request.user)
            if data.get("operator"):
                rows = rows.filter(actor__username__icontains=data["operator"])
            if data["activity"]:
                rows = rows.filter(operation=data["activity"])
            stamp = "created_at"
        else:
            rows = shifts.select_related("store", "terminal", "cashier", "closed_by")
            if data["status"]:
                rows = rows.filter(active=True if data["status"] == "open" else None)
            stamp = "opened_at"
        for key, bound, lookup in (("start", time.min, "gte"), ("end", time.max, "lte")):
            if data[key]:
                instant = timezone.make_aware(datetime.combine(data[key], bound))
                rows = rows.filter(**{f"{stamp}__{lookup}": instant})
        page = Paginator(rows.order_by("-" + stamp, "-pk"), int(data["size"] or 10)).get_page(
            request.GET.get("event_page" if embedded else "p"))
        for item in page:
            if events:
                item.display = ACTIVITIES.get(item.operation, item.operation.replace("_", " ").capitalize())
            else:
                item.variance = drawers.variance(item)
    return {"filters": form, "records": page, "events_tab": events, "embedded": embedded,
            "mode": mode, "selected": selected, "branches": branches}


@login_required
@never_cache
@require_GET
def archive(request):
    scope = current_workspace(request.user, request.session)
    if not scope:
        raise PermissionDenied
    business = get_object_or_404(BusinessEntity, pk=scope.business_id, is_active=True)
    mode = "owner" if drawers.can_monitor(request.user, business) else access(request.user, scope)
    tab = request.GET.get("tab", "shifts")
    if not mode or tab not in ("events", "shifts"):
        raise PermissionDenied
    branches = Store.objects.filter(business_entity=business)
    if mode != "owner":
        branches = branches.filter(pk=scope.branch_id)
    context = listing(request, business, list(branches.order_by("name", "pk")),
                      request.GET.get("branch", ""), mode, tab == "events")
    return render(request, "sales/drawer_activity.html", {
        "title": "Shift and drawer history", "business": business, **context,
    })
