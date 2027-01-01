"""Cash collection independent of opening or closing a cashier shift."""
from dataclasses import replace
from decimal import Decimal
from uuid import UUID, uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import F
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.audit_logs import services as audit
from apps.core import store_pos
from apps.core.action_registry import action_for
from apps.stores.models import BusinessEntity, POSTerminal, POSTerminalLease
from . import collections, shifts
from .models import CashCollection, CashierShift, DrawerPickup, ShiftEvent, ShiftPolicy

COLLECT = action_for(store_pos.POS, "terminal", "collect_cash")
HANDOVER = action_for(store_pos.POS, "terminal", "handover_cash")


def allowed(actor, business, scope):
    if actor.pk == business.primary_owner_id:
        return collections.can_monitor(actor, business)
    return bool(scope.branch_id and store_pos.synchronized() and store_pos.permitted(
        actor, scope, (store_pos.OPEN, collections.RECEIVE, COLLECT)))


def can_process(actor, business, scope):
    if actor.pk == business.primary_owner_id:
        return collections.can_monitor(actor, business)
    return bool(scope.branch_id and store_pos.synchronized() and store_pos.permitted(
        actor, scope, (collections.RECEIVE, COLLECT)))


def delegates(scope, till, source, selected=None):
    branch = replace(scope, branch_id=till.store_id)
    business = till.store.business_entity
    excluded = [business.primary_owner_id, source.cashier_id]
    return [user for user in collections.candidates(branch, till.store, excluded, selected)
            if can_process(user, business, branch)]


def assignments(user, business, scope):
    if user.pk == business.primary_owner_id and collections.can_monitor(user, business):
        return DrawerPickup.objects.filter(
            active=True, collector=user, cashier_request__isnull=False,
            terminal__store__business_entity=business, source__store=F("terminal__store"),
        ).select_related("terminal", "terminal__store").order_by("pk")
    if not scope.branch_id or not store_pos.ready():
        return []
    rows = DrawerPickup.objects.filter(
        active=True, collector=user, terminal__store_id=scope.branch_id,
        terminal__store__business_entity=business, source__store_id=scope.branch_id,
    ).select_related("terminal").order_by("pk")
    return rows if rows.exists() and can_process(user, business, scope) else []


def check_access(actor, business, scope, job):
    if job and job.collector_id == actor.pk:
        if can_process(actor, business, scope):
            return
    elif allowed(actor, business, scope):
        return
    raise PermissionDenied


def live(terminal):
    return DrawerPickup.objects.filter(terminal=terminal, active=True).select_related("collector").first()


def paused(terminal):
    return DrawerPickup.objects.filter(terminal=terminal, active=True, accepted_at__isnull=False).exists()


def log(request, job, action):
    audit.record(audit.Action.OTHER, "pos_pickups", request=request, instance=job, message=action,
                 new={"source": job.source_id, "terminal": job.terminal_id, "collector": job.collector_id,
                      "amount": str(job.amount), "remaining": str(job.remaining)})


def cancel(request, job, note):
    job.active = None
    job.cancelled_at, job.cancelled_by, job.note = timezone.now(), request.user, note
    job.save()
    log(request, job, "Collection cancelled")


def complete(request, job, count, amount, note):
    job.active = None
    job.completed_at, job.counted, job.amount = timezone.now(), count, amount
    job.remaining, job.note = count - amount, note
    job.save()
    # Standalone events carry the new handover balance. In-shift events are withdrawals.
    ShiftEvent.objects.create(shift=job.source, actor=request.user, key=uuid4(),
                              operation="retained" if job.standalone else "pickup",
                              amount=job.remaining if job.standalone else amount, note=note)
    confirmed = job.standalone or job.collector_id == request.user.pk
    CashCollection.objects.create(
        shift=job.source, pickup=job, close_slot=None, business_id=job.source.store.business_entity_id,
        recipient=job.collector, expected=amount, received=amount if confirmed else None,
        acknowledged_at=job.completed_at if confirmed else None, note=note if confirmed else "")
    log(request, job, "Cash collected" if confirmed else "Cash released for receipt")


def request_from_shift(request, scope, shift, data):
    business = shift.store.business_entity
    selected = data.get("recipient") if data["action"] == "pickup_request" else None
    if data["action"] == "pickup_request" and not isinstance(selected, str):
        return shifts.error("Choose a collector.")
    choices = delegates(scope, shift.terminal, shift, selected)
    owner = business.primary_owner
    if owner and selected in (None, str(owner.pk)) and can_process(owner, business, scope):
        choices.insert(0, owner)
    if data["action"] == "pickup_options":
        return JsonResponse({"collectors": [
            {"id": str(u.pk), "name": u.username, "owner": u == owner} for u in choices]})
    if len(choices) != 1:
        return shifts.error("This collector is unavailable. Reopen Request collection to choose another person.")
    amount = shifts.cash(data.get("amount"))
    if not amount:
        return shifts.error("Enter an amount greater than zero with up to two decimal places.")
    total = Decimal(shifts.reading(shift)["Expected cash"])
    if amount > total:
        return shifts.error("The requested amount exceeds the expected drawer cash. Enter a smaller amount.")
    try:
        key = UUID(str(data.get("key")))
    except ValueError:
        return shifts.error("Reopen Request collection to try again.")
    if DrawerPickup.objects.filter(cashier_request=key).exists():
        return shifts.error("This request was already submitted. Refresh the shift.")
    collector = choices[0]
    job = DrawerPickup.objects.create(
        terminal=shift.terminal, source=shift, collector=collector, standalone=False, expected=total,
        amount=amount, cashier_request=key,
        collector_ready_at=timezone.now() if collector == request.user else None)
    log(request, job, "Cashier requested collection")
    return None


def cashier_action(request, scope, shift, job, data, rights):
    if (not job or job.standalone or not shift or job.source_id != shift.pk
            or request.user.pk != shift.cashier_id or data.get("shift") != shift.pk
            or data.get("pickup") != job.pk or data.get("ack") is not True):
        raise PermissionDenied
    if data["action"] == "pickup_cancel":
        cancel(request, job, "Cancelled by cashier before transfer")
        return None
    if job.waiting_for_collector:
        return shifts.error("Wait for the collector to confirm they are ready. Selling can continue.")
    business = shift.store.business_entity
    if (request.user.pk != business.primary_owner_id and "handover_cash" not in rights
            or not can_process(job.collector, business, scope)):
        raise PermissionDenied
    total = Decimal(shifts.reading(shift)["Expected cash"])
    if job.amount > total:
        return shifts.error("Not enough cash. Cancel this request and verify the balance.")
    if data["action"] == "pickup_accept" and not job.accepted_at:
        job.accepted_at = timezone.now()
        job.expected = total
        job.save()
        log(request, job, "Cashier paused selling")
    elif data["action"] == "pickup_release" and job.accepted_at and total == job.expected:
        complete(request, job, total, job.amount, "Mid-shift collection")
    else:
        return shifts.error("Collection changed. Refresh the shift.")
    return None


def state(terminal):
    source = CashierShift.objects.filter(terminal=terminal, store_id=terminal.store_id).order_by("-pk").first()
    if not source or not ShiftPolicy.objects.filter(business_id=terminal.store.business_entity_id, enabled=True).exists():
        return source, None, "No tracked drawer balance."
    if source.active:
        if shifts.reconciling(source):
            return source, None, "The cashier is closing this shift."
        return source, Decimal(shifts.reading(source)["Expected cash"]), ""
    if POSTerminalLease.objects.filter(terminal=terminal, expires_at__gt=timezone.now()).exists():
        return source, None, "Release this terminal before collecting retained cash."
    transfer = shifts.handover(source)
    if transfer["pending"] or transfer["balance"] is None:
        return source, None, "Review the handover count first."
    return source, Decimal(transfer["balance"]), ""


def conflict(request, message):
    return render(request, "sales/pickup_notice.html", {"message": message}, status=409)


def write(request, scope, pk):
    fields = {"csrfmiddlewaretoken", "revision", "action", "source", "job", "amount", "count", "note", "confirm", "collector"}
    data = request.POST
    if (request.GET or request.FILES or set(data) - fields or any(len(v) != 1 for _, v in data.lists())
            or data.get("revision") != scope.revision or data.get("confirm") != "yes"):
        raise PermissionDenied
    action = data.get("action")
    note = data.get("note", "").strip()
    if len(note) > 240:
        raise PermissionDenied
    with collections.coordinated_runtime_transaction(scope.business_id, (store_pos.POS,)) as business:
        if collections.current_workspace(request.user, request.session) != scope:
            raise PermissionDenied
        till = get_object_or_404(terminals(request, business, scope).select_for_update(), pk=pk)
        job = live(till)
        check_access(request.user, business, scope, job)
        if "collector" in data and (request.user.pk != business.primary_owner_id or action not in ("start", "request")):
            raise PermissionDenied
        if data.get("job") != str(job.pk if job else 0):
            return conflict(request, "This request changed. Refresh the drawer.")
        if action == "cancel" and job:
            if request.user.pk not in (job.collector_id, business.primary_owner_id) or not note:
                raise PermissionDenied
            cancel(request, job, note)
        else:
            source, balance, reason = state(till)
            if reason or not source or data.get("source") != str(source.pk) or balance <= 0:
                return conflict(request, reason or "Balance or shift changed. Refresh the drawer.")
            amount = shifts.cash(data.get("amount"))
            if action == "ready":
                if (not job or not job.waiting_for_collector or job.collector_id != request.user.pk
                        or job.source_id != source.pk or not source.active or job.standalone):
                    raise PermissionDenied
                if job.amount > balance:
                    return conflict(request, "This amount is no longer available. Cancel and request a smaller amount.")
                job.collector_ready_at = timezone.now()
                job.save(update_fields=["collector_ready_at"])
                log(request, job, "Collector ready for handover")
                messages.success(request, "Ready for handover. The cashier can now pause sales.")
                return redirect("sales:drawer_pickup", pk=pk)
            elif not job and action == ("request" if source.active else "start"):
                if source.active and source.cashier_id == request.user.pk != business.primary_owner_id:
                    return conflict(request, "Use Shift # → Request collection in POS to choose another collector.")
                if source.active and (not amount or amount > balance):
                    return conflict(request, "Enter a positive amount within the expected drawer balance.")
                collector = request.user
                selected = data.get("collector", "self")
                if selected != "self":
                    choices = delegates(scope, till, source, selected)
                    if not choices:
                        raise PermissionDenied
                    collector = choices[0]
                job = DrawerPickup.objects.create(
                    terminal=till, collector=collector, source=source, standalone=not source.active,
                    amount=amount if source.active else None, expected=balance,
                    accepted_at=None if source.active else timezone.now())
                if collector != request.user:
                    messages.success(request, f"Collection assigned to {collector.username}.")
                log(request, job, "Collection requested" if source.active else "Standalone count started")
            elif (action == "finish" and job and job.standalone and not source.active
                  and job.source_id == source.pk and job.collector_id == request.user.pk and job.expected == balance):
                count = shifts.cash(data.get("count"))
                if not amount or count is None or amount > count or (count != balance and not note):
                    return conflict(request, "Check the count and collection amount. Explain any difference.")
                complete(request, job, count, amount, note)
                messages.success(request, "Cash collected. The new balance is ready for handover.")
            else:
                raise PermissionDenied
    if not allowed(request.user, business, scope):
        return redirect("sales:cash_collections")
    return redirect("sales:drawer_pickup", pk=pk)


def terminals(request, business, scope):
    rows = POSTerminal.objects.filter(store__business_entity=business).select_related("store")
    if request.user.pk != business.primary_owner_id:
        rows = rows.filter(store_id=scope.branch_id)
    return rows


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def page(request, pk):
    scope = collections.current_workspace(request.user, request.session)
    if not scope or not store_pos.ready():
        raise PermissionDenied
    if request.method == "POST":
        return write(request, scope, pk)
    business = get_object_or_404(BusinessEntity, pk=scope.business_id, is_active=True)
    till = get_object_or_404(terminals(request, business, scope), pk=pk)
    job = live(till)
    check_access(request.user, business, scope, job)
    source, balance, reason = state(till)
    history = DrawerPickup.objects.filter(terminal=till, source__store=till.store).select_related(
        "collector", "cancelled_by").order_by("-pk")
    owner = request.user.pk == business.primary_owner_id
    if not owner:
        history = history.filter(collector=request.user)
    return render(request, "sales/pickup.html", {
        "delegates": delegates(scope, till, source) if owner and not job and balance and balance > 0 else [],
        "title": "Collect cash", "terminal": till, "source": source, "balance": balance,
        "reason": reason, "job": job, "revision": scope.revision, "owner": owner,
        "mine": job and job.collector_id == request.user.pk, "history": history[:20],
    })
