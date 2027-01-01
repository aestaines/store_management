"""Read-only POS monitoring. Never acquire a lease or mutate the selected branch."""
from collections import defaultdict
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Exists, F, OuterRef, Q, Subquery, Sum
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import BusinessEntity, POSTerminal, Store
from . import drawer_activity, drawers, pos_today
from .models import CashierShift, DrawerPickup, Payment, ShiftEvent, ShiftPolicy
from .shifts import cash_summary


def snapshot(terminals, request):
    shifts = CashierShift.objects.filter(terminal_id=OuterRef("pk"), store_id=OuterRef("store_id"), active=True)
    jobs = DrawerPickup.objects.filter(terminal_id=OuterRef("pk"), active=True,
                                       source__terminal_id=OuterRef("pk"), source__store_id=OuterRef("store_id"))
    terminals = terminals.annotate(has_shift=Exists(shifts), collecting=Exists(jobs))
    counts = terminals.aggregate(total=Count("pk"), opened=Count("pk", filter=Q(has_shift=True)),
                                  pickups=Count("pk", filter=Q(collecting=True)))
    page = Paginator(terminals.select_related("store").order_by("store__name", "store_id", "code", "pk"),
                     25).get_page(request.GET.get("page"))
    ids = [t.pk for t in page]
    latest = ShiftEvent.objects.filter(shift_id=OuterRef("pk"), operation__in=("begin_close", "cancel_close"))
    active = CashierShift.objects.filter(terminal_id__in=ids, store_id=F("terminal__store_id"), active=True)
    by_terminal = {s.terminal_id: s for s in active.select_related("cashier").annotate(
        transition=Subquery(latest.order_by("-pk").values("operation")[:1]))}
    pickups = {p.terminal_id: p for p in DrawerPickup.objects.filter(
        terminal_id__in=ids, active=True, source__store_id=F("terminal__store_id"),
        source__terminal_id=F("terminal_id")).select_related("collector")}

    # Aggregate independently so split payments never multiply drawer movements.
    shift_ids = [s.pk for s in by_terminal.values()]
    payments = Payment.objects.filter(sale__shift_id__in=shift_ids, method="cash",
                                      sale__store_id=F("sale__shift__store_id"),
                                      sale__terminal_id=F("sale__shift__terminal_id"),
                                      sale__cashier_id=F("sale__shift__cashier_id"))
    cash = dict(payments.order_by().values("sale__shift_id").annotate(
        value=Sum("amount")).values_list("sale__shift_id", "value"))
    movements = defaultdict(dict)
    for event in ShiftEvent.objects.filter(shift_id__in=shift_ids).order_by().values(
            "shift_id", "operation").annotate(value=Sum("amount")):
        movements[event["shift_id"]][event["operation"]] = event["value"]
    for terminal in page:
        shift = terminal.shift = by_terminal.get(terminal.pk)
        terminal.job = pickups.get(terminal.pk)
        terminal.state = "No open shift"
        if shift:
            terminal.state = "Reconciling" if shift.transition == "begin_close" else "Open"
            terminal.cash = cash.get(shift.pk, Decimal(0))
            terminal.expected = cash_summary(shift.opening, {"cash": terminal.cash},
                                             movements[shift.pk])["Expected cash"]
    return {"counts": counts, "page": page, "as_of": timezone.now()}


@login_required
@never_cache
@require_GET
def dashboard(request):
    scope = current_workspace(request.user, request.session)
    sales = request.GET.get("view") == "sales"
    keys = {"branch", "page", "view", "group", "alerts"} if sales else {"branch", "page"}
    if not scope or any(k not in keys or len(v) != 1 for k, v in request.GET.lists()):
        raise PermissionDenied
    business = get_object_or_404(BusinessEntity, pk=scope.business_id, is_active=True)
    owner = drawers.can_monitor(request.user, business)
    branches = Store.objects.filter(business_entity=business)
    if not owner:
        if drawer_activity.access(request.user, scope) != "branch":
            raise PermissionDenied
        branches = branches.filter(pk=scope.branch_id)
    branches = list(branches.order_by("name", "pk"))
    selected = request.GET.get("branch", "")
    allowed = {str(b.pk) for b in branches}
    if selected and selected not in allowed:
        raise PermissionDenied
    revision = request.headers.get("X-POS-Workspace")
    if revision is not None and revision != scope.revision:
        raise PermissionDenied
    stores = [selected] if selected else allowed
    if sales:
        if not owner or request.GET.get("group", "branch") not in pos_today.GROUPS:
            raise PermissionDenied
        data = pos_today.report(business, stores, request.GET)
        partial = "sales/_pos_today.html"
    else:
        terminals = POSTerminal.objects.filter(store__business_entity=business, store_id__in=stores)
        data = snapshot(terminals, request)
        data["tracking"] = ShiftPolicy.objects.filter(business=business, enabled=True).exists()
        partial = "sales/_live_pos.html"
    return render(request, partial if revision is not None else "sales/live_pos.html", {
        "title": "Live POS", "business": business, "owner": owner, "branches": branches,
        "selected": selected, "revision": scope.revision, "sales_view": sales, "partial": partial, **data,
    })
