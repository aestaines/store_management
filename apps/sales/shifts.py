"""Terminal-scoped drawer sessions, serialized with checkout by the terminal lock."""
import json
import re
from decimal import Decimal
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db.models import Sum
from django.http import JsonResponse
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.core import store_pos
from apps.stores.models import POSTerminal
from .models import CashierShift, Payment, ShiftEvent, ShiftPolicy
from .terminal_views import get_owned_terminal


def checkout_shift(store, terminal, user, request):
    from .services import SaleError
    if not ShiftPolicy.objects.filter(business_id=store.business_entity_id, enabled=True).exists():
        return None
    shift = CashierShift.objects.select_for_update().filter(
        store=store, terminal=terminal, cashier=user, active=True).first()
    if not shift or not request or request.headers.get("X-POS-Shift") != str(shift.pk):
        raise SaleError("Open or refresh your cashier shift before charging this sale.")
    return shift


def reading(shift):
    payments = Payment.objects.filter(sale__shift=shift, sale__store=shift.store,
                                      sale__terminal=shift.terminal, sale__cashier=shift.cashier)
    totals = dict(payments.order_by().values("method").annotate(value=Sum("amount")).values_list("method", "value"))
    movements = dict(shift.events.values("operation").annotate(value=Sum("amount")).values_list("operation", "value"))
    incoming = movements.get("cash_in", Decimal("0"))
    outgoing = movements.get("cash_out", Decimal("0"))
    cash = totals.pop("cash", Decimal("0"))
    return {"Opening cash": str(shift.opening), "Cash sales": str(cash), "Cash in": str(incoming),
            "Cash out": str(outgoing), "Expected cash": str(shift.opening + cash + incoming - outgoing),
            **{Payment.Method(method).label: str(value) for method, value in totals.items()}}


def error(message):
    return JsonResponse({"error": message}, status=400)


def cash(raw):
    if isinstance(raw, str) and re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,2})?", raw):
        return Decimal(raw)
    return None


def handover(previous):
    if not previous:
        return {"balance": "0.00", "reference": "first", "pending": False}
    event = previous.events.filter(operation__in=("recount", "verified")).order_by("-pk").first()
    amount = event.amount if event and event.operation == "verified" else previous.retained
    return {"balance": str(amount) if amount is not None else None,
            "reference": f"{previous.pk}-{event.pk if event else 0}",
            "pending": bool(event and event.operation == "recount")}


def dispatch(request):
    # The POS guard supplies workspace, page authorization and transaction.
    scope = getattr(request, "shift_workspace", None)
    if not scope or request.method != "POST" or request.GET:
        raise PermissionDenied
    try:
        data = json.loads(request.body)
    except (ValueError, RecursionError):
        return error("Invalid shift request.")
    if not isinstance(data, dict) or set(data) - {"action", "key", "amount", "note", "shift", "version",
                                                 "ack", "reference", "received", "mode", "portion", "recipient"}:
        return error("Invalid shift fields.")
    op = data.get("action")
    if not isinstance(op, str):
        return error("Select a shift action.")
    store = request.pos_store
    actor = request.user
    owner = store.business_entity.primary_owner_id == actor.pk
    terminal, failure = get_owned_terminal(request, store)
    if failure is not None:
        return failure
    terminal = POSTerminal.objects.select_for_update().get(pk=terminal.pk, store=store)
    enabled = ShiftPolicy.objects.filter(business_id=scope.business_id, enabled=True).exists()
    rights = {c.action for c in store_pos.POS_ACTIONS[5:]
              if store_pos.permitted(actor, scope, (store_pos.OPEN, c))}
    rows = CashierShift.objects.filter(terminal=terminal, store=store)
    shift = rows.select_for_update().filter(active=True).first()
    previous = rows.filter(closed_at__isnull=False).order_by("-pk").first()
    transfer = handover(previous)
    mine = bool(shift and shift.cashier_id == actor.pk)
    report = None
    version = lambda row: f"{row.events.count()}-{row.sale_set.count()}"
    if op in ("enable", "disable"):
        if not owner:
            raise PermissionDenied
        if op == "disable" and CashierShift.objects.filter(store__business_entity_id=scope.business_id,
                                                           active=True).exists():
            return error("Close every active shift in this business before disabling shifts.")
        if op == "disable":
            for terminal_id in CashierShift.objects.filter(store__business_entity_id=scope.business_id).values_list(
                    "terminal_id", flat=True).distinct():
                last = CashierShift.objects.filter(terminal_id=terminal_id, store__business_entity_id=scope.business_id).latest("pk")
                state = handover(last)
                if state["pending"] or Decimal(state["balance"] or "0"):
                    return error("Collect outstanding drawer cash and resolve counts before disabling shifts.")
        enabled = op == "enable"
        policy, _ = ShiftPolicy.objects.update_or_create(business_id=scope.business_id, defaults={"enabled": enabled})
        audit.record(audit.Action.CONFIG, "pos_shifts", request=request, instance=policy, new={"enabled": enabled})
    elif op != "status":
        if not enabled or op not in rights:
            raise PermissionDenied
        if op == "shift_open":
            if shift or data.get("shift") is not None:
                return error("A shift is already open. Refresh shift details.")
        else:
            if not shift or (not mine and not owner):
                raise PermissionDenied
            if data.get("shift") != shift.pk or data.get("version") != version(shift):
                return error("The shift changed. Refresh before continuing.")
        if op == "shift_read":
            report = reading(shift)
            audit.record(audit.Action.OTHER, "pos_shifts", request=request, instance=shift,
                         message="X-reading", new=report)
        else:
            raw, note = data.get("amount"), data.get("note", "")
            if op == "shift_open" and raw in (None, ""):
                raw = "0"
            if cash(raw) is None:
                return error("Enter an amount with up to two decimal places.")
            amount = Decimal(raw)
            if not isinstance(note, str) or len(note) > 240:
                return error("Use up to 240 characters for remarks.")
            note = note.strip()
            try:
                key = UUID(str(data.get("key")))
            except ValueError:
                return error("Invalid request reference.")
            if ShiftEvent.objects.filter(key=key).exists():
                return error("Already recorded. Refresh the shift.")
            if op in ("cash_in", "cash_out"):
                if not mine or not note or not amount:
                    return error("Record a positive amount and reason on your own shift.")
                if op == "cash_out" and amount > Decimal(reading(shift)["Expected cash"]):
                    return error("Withdrawal exceeds available cash.")
            elif op == "shift_open":
                if data.get("reference") != transfer["reference"] or transfer["pending"]:
                    return error("Refresh the handover. Pending counts require owner review.")
                balance = transfer["balance"]
                received = cash(data.get("received") or balance) if isinstance(data.get("received", ""), str) else None
                if received is None:
                    return error("Count the cash physically present before adding opening cash.")
                if balance is not None and received != Decimal(balance):
                    if not previous:
                        return error("Enter your initial float as additional opening cash.")
                    if not note:
                        return error("Explain the difference before reporting your count.")
                    event = ShiftEvent.objects.create(shift=previous, actor=actor, operation="recount",
                                                      key=key, note=note, amount=received)
                    audit.record(audit.Action.OTHER, "pos_shifts", request=request, instance=event,
                                 message="Opening discrepancy reported", new={"shift": previous.pk})
                    return JsonResponse({"review": True})
                if data.get("ack") is not True:
                    return error("Acknowledge the drawer balance to accept custody.")
                if received + amount >= Decimal("1000000000000"):
                    return error("Opening balance is too large.")
                shift = CashierShift.objects.create(terminal=terminal, store=store, cashier=actor,
                                                    previous=previous, received=received, opening=received + amount)
                amount = shift.opening
                mine = True
            elif op == "shift_close":
                if not mine and not note:
                    return error("Explain why you are closing another cashier’s shift.")
                if data.get("ack") is not True:
                    return error("Confirm the count and cash disposition before closing.")
                mode = data.get("mode")
                portion = cash(data.get("portion"))
                if mode == "leave":
                    retained = amount
                elif mode == "all":
                    retained = Decimal("0")
                elif mode in ("retain", "collect") and portion is not None:
                    retained = portion if mode == "retain" else amount - portion
                else:
                    return error("Choose a cash disposition and enter any required amount.")
                if not 0 <= retained <= amount:
                    return error("The amount must be within the counted cash.")
                collected = amount - retained
                if collected:
                    if not owner and "cash_out" not in rights:
                        raise PermissionDenied
                    recipient = data.get("recipient")
                    if not isinstance(recipient, str) or not recipient.strip() or len(recipient) > 120:
                        return error("Enter the name of the person receiving the collection.")
                    shift.recipient = recipient.strip()
                shift.retained = retained
                report = reading(shift)
                report.update({"Collected at close": str(collected), "Left in drawer": str(retained)})
                report.update({"Counted cash": str(amount), "Variance": str(amount - Decimal(report["Expected cash"]))})
                shift.summary, shift.counted = report, amount
                shift.closed_at, shift.closed_by, shift.active = timezone.now(), actor, None
                shift.save()
            else:
                raise PermissionDenied
            event = ShiftEvent.objects.create(shift=shift, actor=actor, operation=op, key=key, amount=amount, note=note)
            audit.record(audit.Action.OTHER, "pos_shifts", request=request, instance=event, message=op,
                         new={"shift": shift.pk, "amount": str(amount), "branch": store.pk})
            if op == "shift_close":
                transfer = handover(shift)
                shift = None
                mine = False
    if shift and not mine:
        rights = rights.intersection({"shift_close", "shift_read"}) if owner else set()
    history = []
    if enabled and "shift_read" in rights:
        closed = rows.filter(closed_at__isnull=False).select_related("cashier")
        if not owner:
            closed = closed.filter(cashier=actor)
        history = [{"id": row.pk, "cashier": row.cashier.username, "summary": row.summary,
                    "closed": timezone.localtime(row.closed_at).strftime("%Y-%m-%d %H:%M")}
                   for row in closed.order_by("-pk")[:10]]
    return JsonResponse({"handover": transfer if enabled and not shift and "shift_open" in rights else None,
                         "owner": owner, "enabled": enabled, "mine": mine, "rights": sorted(rights),
                         "shift": shift.pk if shift else None, "version": version(shift) if shift else "",
                         "cashier": shift.cashier.username if shift and (mine or owner) else "",
                         "history": history, "report": report})
