"""Terminal-scoped drawer sessions, serialized with checkout by the terminal lock."""
import json
import re
from decimal import Decimal
from uuid import UUID, uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import F, Sum
from django.http import JsonResponse
from django.utils import timezone
from django.urls import reverse

from apps.audit_logs import services as audit
from apps.core import store_pos
from apps.stores.models import POSTerminal
from apps.stores.terminal_services import release_terminal
from .models import CashierShift, CashRefund, Payment, ShiftEvent, ShiftPolicy
from .terminal_views import get_owned_terminal


def reconciling(shift):
    # Transitions are append-only and serialized by the terminal lock.
    return bool(shift and shift.active and shift.events.filter(
        operation__in=("begin_close", "cancel_close")).order_by("-pk").values_list(
            "operation", flat=True).first() == "begin_close")


def checkout_shift(store, terminal, user, request):
    from .services import SaleError
    from .pickups import paused
    if terminal and paused(terminal):
        raise SaleError("Cash collection in progress. Wait for release.")
    if not ShiftPolicy.objects.filter(business_id=store.business_entity_id, enabled=True).exists():
        return None
    shift = CashierShift.objects.select_for_update().filter(
        store=store, terminal=terminal, cashier=user, active=True).first()
    if not shift or reconciling(shift) or not request or request.headers.get("X-POS-Shift") != str(shift.pk):
        raise SaleError("Open or refresh your cashier shift before charging this sale.")
    return shift


def reading(shift):
    payments = Payment.objects.filter(sale__shift=shift, sale__store=shift.store,
                                      sale__terminal=shift.terminal, sale__cashier=shift.cashier)
    totals = dict(payments.order_by().values("method").annotate(value=Sum("amount")).values_list("method", "value"))
    movements = dict(shift.events.values("operation").annotate(value=Sum("amount")).values_list("operation", "value"))
    result = cash_summary(shift.opening, totals, movements)
    from apps.obligations.models import Receivable
    credit = Receivable.objects.filter(sale__shift=shift, sale__store=shift.store,
                                      sale__terminal=shift.terminal, sale__cashier=shift.cashier,
                                      store=shift.store).aggregate(total=Sum("amount"))["total"]
    if credit:
        result["Credit sales (unpaid at checkout)"] = str(credit)
    return result


def cash_summary(opening, totals, movements):
    incoming = movements.get("cash_in", Decimal("0"))
    outgoing = movements.get("cash_out", Decimal("0"))
    refunds = movements.get("cash_refund", Decimal("0"))
    picked = movements.get("pickup", Decimal("0"))
    cash = totals.get("cash", Decimal("0"))
    return {"Opening cash": str(opening), "Cash sales": str(cash), "Cash in": str(incoming),
            "Cash out": str(outgoing), "Cash refunds": str(refunds),
            "Mid-shift collections": str(picked),
            "Expected cash": str(opening + cash + incoming - outgoing - refunds - picked),
            **{Payment.Method(method).label: str(value) for method, value in totals.items() if method != "cash"}}


def error(message):
    return JsonResponse({"error": message}, status=400)


def cash(raw):
    if isinstance(raw, str) and re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,2})?", raw):
        return Decimal(raw)
    return None


def handover(previous):
    if not previous:
        return {"balance": "0.00", "reference": "first", "pending": False}
    event = previous.events.filter(operation__in=("recount", "verified", "retained")).order_by("-pk").first()
    last_balance = event
    if event and event.operation == "recount":
        last_balance = previous.events.filter(operation__in=("verified", "retained")).order_by("-pk").first()
    amount = last_balance.amount if last_balance else previous.retained
    return {"balance": str(amount) if amount is not None else None,
            "reference": f"{previous.pk}-{event.pk if event else 0}",
            "pending": bool(event and event.operation == "recount")}


def payable(scope):
    return CashRefund.objects.filter(
        store_id=scope.branch_id, store__business_entity_id=scope.business_id, event__isnull=True,
        returned__sale__store_id=scope.branch_id, returned__sale__warehouse__store_id=scope.branch_id,
        returned__refund_method="cash", returned__refund_amount__gt=0,
        returned__proposal__method="cash", returned__proposal__reviewer__isnull=False,
        returned__proposal__decided__isnull=False, returned__proposal__rejection="",
        returned__proposal__sale_id=F("returned__sale_id"),
        returned__proposal__amount=F("returned__refund_amount"),
    ).exclude(returned__proposal__reviewer_id=F("returned__proposal__requester_id"))


def pending_holds(shift):
    from .models import SuspendedSale
    from django.db.models import Q
    # Include pre-upgrade carts owned by this cashier in the same branch.
    return SuspendedSale.objects.filter(
        Q(shift=shift) | Q(shift__isnull=True), store=shift.store, cashier=shift.cashier,
    )


def dispatch(request):
    from . import collections, pickups, drawer_activity
    # The POS guard supplies workspace, page authorization and transaction.
    scope = getattr(request, "shift_workspace", None)
    if not scope or request.method != "POST" or request.GET:
        raise PermissionDenied
    try:
        data = json.loads(request.body)
    except (ValueError, RecursionError):
        return error("Invalid shift request.")
    if not isinstance(data, dict) or set(data) - {"action", "key", "amount", "note", "shift", "version",
                                                 "ack", "reference", "received", "mode", "portion", "recipient", "refund", "pickup", "expense_request"}:
        return error("Invalid shift fields.")
    op = data.get("action")
    if not isinstance(op, str):
        return error("Select a shift action.")
    if "expense_request" in data and op != "cash_out":
        return error("Expense payment requires Cash out.")
    store = request.pos_store
    actor = request.user
    owner = store.business_entity.primary_owner_id == actor.pk
    terminal, failure = get_owned_terminal(request, store)
    if failure is not None:
        return failure
    terminal = POSTerminal.objects.select_for_update().get(pk=terminal.pk, store=store)
    enabled = ShiftPolicy.objects.filter(business_id=scope.business_id, enabled=True).exists()
    separate = (collections.RECEIVE, pickups.COLLECT, pickups.HANDOVER, drawer_activity.BRANCH)
    rights = {c.action for c in store_pos.POS_ACTIONS[5:]
              if c not in separate and store_pos.permitted(actor, scope, (store_pos.OPEN, c))}
    rows = CashierShift.objects.filter(terminal=terminal, store=store)
    shift = rows.select_for_update().filter(active=True).first()
    previous = rows.filter(closed_at__isnull=False).order_by("-pk").first()
    transfer = handover(previous)
    mine = bool(shift and shift.cashier_id == actor.pk)
    report = None
    closing = reconciling(shift)
    closing_receipt = None
    version = lambda row: f"{row.events.count()}-{row.sale_set.count()}"
    job = pickups.live(terminal)
    if enabled and (mine or op == "shift_open") and (owner or store_pos.permitted(actor, scope, (store_pos.OPEN, pickups.HANDOVER))):
        rights.add("handover_cash")
    if op in ("pickup_options", "pickup_request"):
        if (not mine or closing or "handover_cash" not in rights or data.get("shift") != shift.pk
                or request.headers.get("X-POS-Shift") != str(shift.pk)):
            raise PermissionDenied
        if job:
            return error("This drawer already has a collection request. Refresh to see its status.")
        response = pickups.request_from_shift(request, scope, shift, data)
        if response is not None:
            return response
        job = pickups.live(terminal)
    elif op in ("pickup_accept", "pickup_cancel", "pickup_release"):
        failure = pickups.cashier_action(request, scope, shift, job, data, rights)
        if failure is not None:
            return failure
        job = pickups.live(terminal)
    elif job and op != "status" and (job.accepted_at or op in ("begin_close", "disable")):
        return error("Complete or cancel the collection before continuing.")
    elif op in ("enable", "disable"):
        if not owner:
            raise PermissionDenied
        if op == "disable" and CashierShift.objects.filter(store__business_entity_id=scope.business_id,
                                                           active=True).exists():
            return error("Close every active shift in this business before disabling shifts.")
        if op == "disable":
            if CashRefund.objects.filter(store__business_entity_id=scope.business_id, event__isnull=True).exists():
                return error("Complete outstanding cash refunds before disabling shifts.")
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
        required = "shift_close" if op in ("begin_close", "cancel_close", "review_close") else op
        if not enabled or required not in rights:
            raise PermissionDenied
        if op == "shift_open":
            if shift or data.get("shift") is not None:
                return error("A shift is already open. Refresh shift details.")
        else:
            if not shift or (not mine and not owner):
                raise PermissionDenied
            if data.get("shift") != shift.pk or data.get("version") != version(shift):
                return error("The shift changed. Refresh before continuing.")
        if op in ("begin_close", "review_close", "shift_close"):
            count = pending_holds(shift).count()
            if count:
                return error(f"Resolve {count} held sale{'s' if count != 1 else ''} before closing this shift. "
                             "Resume and charge each sale or discard it from Held sales.")
        if op in ("begin_close", "cancel_close"):
            if closing == (op == "begin_close"):
                return error("Refresh to see the current closing stage.")
            closing = op == "begin_close"
            event = ShiftEvent.objects.create(shift=shift, actor=actor, operation=op, amount=0, key=uuid4())
            audit.record(audit.Action.OTHER, "pos_shifts", request=request, instance=event,
                         message=op, new={"shift": shift.pk, "branch": store.pk})
        elif closing and op not in ("shift_close", "review_close"):
            return error("Reconciliation is in progress. Cancel it to resume selling.")
        elif op in ("shift_close", "review_close") and not closing:
            return error("Begin reconciliation before closing the shift.")
        elif op == "shift_read":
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
            if op == "cash_refund":
                if not mine or request.headers.get("X-POS-Shift") != str(shift.pk):
                    raise PermissionDenied
                if type(data.get("refund")) is not int or not 0 < data["refund"] < 2**63 or data.get("ack") is not True:
                    return error("Confirm the approved refund before paying.")
                payout = payable(scope).select_for_update().select_related("returned").filter(pk=data["refund"]).first()
                if not payout or payout.returned.refund_amount != amount:
                    return error("Refund unavailable, changed or already paid. Refresh before handing over cash.")
                if amount > Decimal(reading(shift)["Expected cash"]):
                    return error("Insufficient drawer cash. Use another funded drawer at this branch.")
                note = payout.returned.number
            elif op in ("cash_in", "cash_out"):
                linked_expense = "expense_request" in data
                if not mine or not amount or (not note and not linked_expense):
                    return error("Record a positive amount and reason on your own shift.")
                if linked_expense and (type(data["expense_request"]) is not int
                        or not 0 < data["expense_request"] < 2**63 or data.get("ack") is not True
                        or request.headers.get("X-POS-Shift") != str(shift.pk)):
                    return error("Confirm the approved expense before paying.")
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
            elif op in ("shift_close", "review_close"):
                if not mine and not note:
                    return error("Explain why you are closing another cashier’s shift.")
                if op == "shift_close" and data.get("ack") is not True:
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
                    selected = data.get("recipient")
                    choices = collections.recipients(scope, store, shift, actor, selected) if selected else []
                    if not choices:
                        return error("Choose an authorized cash recipient from the list.")
                    recipient = choices[0]
                    shift.recipient = recipient.username[:120]
                personal = bool(collected and recipient.pk == actor.pk)
                shift.retained = retained
                report = reading(shift)
                report.update({"Collected at close": str(collected), "Left in drawer": str(retained)})
                report.update({"Counted cash": str(amount), "Variance": str(amount - Decimal(report["Expected cash"]))})
                if op == "review_close":
                    return JsonResponse({"preview": report, "recipient": shift.recipient, "personal": personal})
                closing_receipt = {"id": shift.pk, "cashier": shift.cashier.username,
                          "recipient": shift.recipient, "personal": personal, "terminal": terminal.code, "branch": store.name,
                          "time": timezone.localtime().strftime("%Y-%m-%d %H:%M")}
                shift.summary, shift.counted = report, amount
                shift.closed_at, shift.closed_by, shift.active = timezone.now(), actor, None
                shift.save()
                if collected:
                    collections.assign(request, shift, recipient, collected)
            else:
                raise PermissionDenied
            if op == "cash_out" and "expense_request" in data:
                from apps.core import store_treasury
                from apps.treasury import services as treasury
                try:
                    with store_treasury.authorization(actor, scope, "expenses", "pay_drawer"):
                        event = treasury.pay_drawer(scope, actor, pk=data["expense_request"],
                                                    shift=shift, key=key, amount=amount)
                except (treasury.TreasuryError, ValidationError) as exc:
                    return error(str(exc))
            else:
                event = ShiftEvent.objects.create(shift=shift, actor=actor, operation=op, key=key, amount=amount, note=note)
            if op == "cash_refund":
                payout.event = event
                payout.save(update_fields=["event"])
            audit.record(audit.Action.OTHER, "pos_shifts", request=request, instance=event, message=op,
                         new={"shift": shift.pk, "amount": str(amount), "branch": store.pk})
            if op == "shift_close":
                if not release_terminal(terminal_id=terminal.pk, user=actor,
                                        session_key=request.session.session_key,
                                        token=request.session.get("pos_terminal_token")):
                    raise PermissionDenied("The terminal lease changed during reconciliation.")
                request.session.pop("pos_terminal_id", None)
                request.session.pop("pos_terminal_token", None)
                closing = False
                transfer = handover(shift)
                shift = None
                mine = False
    if shift and not mine:
        rights = rights.intersection({"shift_close", "shift_read"}) if owner else set()
    history = []
    can_browse = "shift_read" in rights or (mine and store_pos.permitted(actor, scope, (drawer_activity.BRANCH,)))
    if enabled and "shift_read" in rights:
        closed = rows.filter(closed_at__isnull=False).select_related("cashier")
        if not owner:
            closed = closed.filter(cashier=actor)
        history = [{"id": row.pk, "cashier": row.cashier.username, "summary": row.summary,
                    "closed": timezone.localtime(row.closed_at).strftime("%Y-%m-%d %H:%M")}
                   for row in closed.order_by("-closed_at", "-pk")[:3]]
    refunds = []
    if mine and enabled and not closing and "cash_refund" in rights:
        refunds = [{"id": row.pk, "number": row.returned.number, "sale": row.returned.sale.number,
                    "amount": str(row.returned.refund_amount)}
                   for row in payable(scope).select_related("returned__sale").order_by("pk")]
    expense_payments = []
    from apps.core import store_treasury
    if mine and enabled and not closing and "cash_out" in rights and store_treasury.allowed(
            actor, scope, "expenses", "pay_drawer"):
        from apps.treasury.models import ExpenseRequest
        expense_payments = [{"id": row.pk, "payee": row.payee, "description": row.description,
                             "amount": str(row.amount)} for row in ExpenseRequest.objects.filter(
            store_id=scope.branch_id, store__business_entity_id=scope.business_id,
            category__business_entity_id=scope.business_id, status=ExpenseRequest.Status.APPROVED,
            drawer_allowed=True).order_by("pk")[:100]]
    recipients = []
    if closing and shift and "shift_close" in rights and (owner or "cash_out" in rights):
        recipients = [{"id": str(user.pk), "name": user.username, "personal": user.pk == actor.pk}
                      for user in collections.recipients(scope, store, shift, actor)]
    pickup = None
    if mine and job:
        pickup = {"id": job.pk, "collector": job.collector.username, "amount": str(job.amount),
                  "waiting": job.waiting_for_collector, "paused": bool(job.accepted_at), "personal": job.collector_id == actor.pk}
    return JsonResponse({"pickup": pickup, "recipients": recipients, "read_at": timezone.localtime().strftime("%Y-%m-%d %H:%M:%S"),
                         "branch": store.name, "refunds": refunds, "expenses": expense_payments, "closing": closing, "closed": closing_receipt,
                         "pending_holds": pending_holds(shift).count() if shift and (mine or owner) else 0,
                         "sales_count": shift.sale_set.count() if mine or (owner and shift) else 0,
                         "handover": transfer if enabled and not shift and "shift_open" in rights else None,
                         "owner": owner, "enabled": enabled, "mine": mine, "rights": sorted(rights),
                         "shift": shift.pk if shift else None, "version": version(shift) if shift else "",
                         "cashier": shift.cashier.username if shift and (mine or owner) else "",
                         "history_url": reverse("sales:drawer_activity") if can_browse else None,
                         "history": history, "report": report})
