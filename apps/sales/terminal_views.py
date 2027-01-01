import json
from django.http import JsonResponse
from django.urls import reverse
from .invoice_allocation import readiness
from django.db import transaction
from .models import CashierShift, ShiftPolicy
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from apps.core.decorators import access_required, personnel_or_legacy
from apps.stores.selectors import get_active_store
from apps.stores.models import POSTerminal, POSTerminalLease
from apps.stores.terminal_services import (
    TerminalLeaseError,
    acquire_terminal,
    release_terminal,
    renew_terminal_lease,
)

USE_POS = "accounts.use_pos"


def terminal_state(request, store, terminal):
    from .shifts import handover, reconciling
    if not hasattr(request, "pos_revision") or not ShiftPolicy.objects.filter(
            business_id=store.business_entity_id, enabled=True).exists():
        return "Available", False
    shifts = CashierShift.objects.filter(store=store, terminal=terminal)
    current = shifts.filter(active=True).first()
    if current:
        if current.cashier_id == request.user.pk:
            return ("Resume reconciliation" if reconciling(current) else "Resume your shift"), False
        if store.business_entity.primary_owner_id == request.user.pk:
            return "Owner recovery", False
        return "Another cashier’s shift", True
    if CashierShift.objects.filter(store__business_entity_id=store.business_entity_id,
                                   cashier=request.user, active=True).exists():
        return "Finish your open shift first", True
    last = shifts.filter(closed_at__isnull=False).order_by("-pk").first()
    if last:
        if handover(last)["pending"]:
            return "Awaiting owner review", True
        return "Accept handover", False
    return "Available", False


def _session_key(request):
    if not request.session.session_key:
        request.session.save()
    return request.session.session_key


def _terminal_context(request):
    store = getattr(request, "pos_store", None) or get_active_store(request.user)
    if store is None:
        return None, None
    return store, _session_key(request)


def get_owned_terminal(request, store):
    """Return the validated terminal and an error response, if the lease is invalid."""
    terminal_id = request.session.get("pos_terminal_id")
    token = request.session.get("pos_terminal_token")
    session_key = _session_key(request)
    if not terminal_id or not token or store is None:
        return None, JsonResponse({"error": "Acquire an available POS terminal before continuing."}, status=423)

    terminal = POSTerminal.objects.filter(
        pk=terminal_id,
        store=store,
        is_active=True,
        store__is_active=True,
    ).first()
    if terminal is None:
        return None, JsonResponse({"error": "Your selected POS terminal is unavailable. Please reconnect."}, status=409)

    try:
        renew_terminal_lease(
            terminal_id=terminal.pk,
            user=request.user,
            session_key=session_key,
            token=token,
        )
    except TerminalLeaseError as exc:
        request.session.pop("pos_terminal_id", None)
        request.session.pop("pos_terminal_token", None)
        return None, JsonResponse({"error": str(exc)}, status=409)
    return terminal, None


def require_owned_terminal(request, store):
    """Backward-compatible guard for POS endpoints that only need validation."""
    _, error = get_owned_terminal(request, store)
    return error


@personnel_or_legacy(access_required(USE_POS))
@require_GET
def api_terminal_options(request):
    store, session_key = _terminal_context(request)
    if store is None:
        return JsonResponse({"error": "No active store is assigned."}, status=400)

    terminals = POSTerminal.objects.filter(store=store, is_active=True).select_related(
        "active_lease__user"
    )
    now = timezone.now()
    from . import pickups
    scope = getattr(request, "shift_workspace", None)
    collect = bool(scope and ShiftPolicy.objects.filter(business_id=scope.business_id, enabled=True).exists()
                   and pickups.allowed(request.user, store.business_entity, scope))
    results = []
    for terminal in terminals:
        lease = getattr(terminal, "active_lease", None)
        owned_by_me = bool(
            lease
            and lease.expires_at > now
            and lease.user_id == request.user.pk
            and lease.session_key == session_key
        )
        in_use = bool(lease and lease.expires_at > now and not owned_by_me)
        state, blocked = terminal_state(request, store, terminal)
        job = pickups.live(terminal)
        issue = readiness(store, terminal)
        recovery = state in ("Resume reconciliation", "Resume your shift", "Owner recovery")
        owner_recovery = bool(in_use and state in ("Resume reconciliation", "Resume your shift")
                              and lease.user_id == store.business_entity.primary_owner_id
                              and lease.user_id != request.user.pk)
        if job:
            state = "Collection in progress" if job.accepted_at else "Collection requested"
        elif owner_recovery:
            state = "Your shift · Owner recovery"
        elif in_use:
            state = "In use"
        elif issue and not recovery and not blocked:
            state = "Invoice unavailable"
        elif state == "Available":
            state = "Ready"
        results.append({
            "state": state, "invoice": issue, "owner_recovery": owner_recovery,
            "collection_url": reverse("sales:drawer_pickup", args=[terminal.pk]) if collect else None,
            "collecting": bool(job),
            "id": terminal.pk,
            "code": terminal.code,
            "name": terminal.name,
            "label": f"{terminal.code} — {terminal.name}",
            "is_default": terminal.is_default,
            "in_use": bool(in_use or (blocked and not owned_by_me) or (job and job.standalone)
                           or (issue and not recovery)),
            "owned_by_me": owned_by_me,
            "occupied_by": lease.user.get_username() if in_use else None,
        })
    return JsonResponse({"terminals": results})


@personnel_or_legacy(access_required(USE_POS))
@require_POST
@transaction.atomic
def api_terminal_acquire(request):
    store, session_key = _terminal_context(request)
    if store is None:
        return JsonResponse({"error": "No active store is assigned."}, status=400)
    try:
        data = json.loads(request.body or "{}")
        terminal_id = int(data.get("terminal_id"))
        current_terminal_id = request.session.get("pos_terminal_id")
        if current_terminal_id and int(current_terminal_id) != terminal_id:
            current_lease = POSTerminalLease.objects.filter(
                terminal_id=current_terminal_id,
                user=request.user,
                session_key=session_key,
                token=request.session.get("pos_terminal_token"),
                expires_at__gt=timezone.now(),
            ).exists()
            if current_lease:
                return JsonResponse(
                    {"error": "Release your currently acquired terminal before switching to another terminal."},
                    status=409,
                )
            request.session.pop("pos_terminal_id", None)
            request.session.pop("pos_terminal_token", None)
        terminal = POSTerminal.objects.select_for_update().get(pk=terminal_id, store=store, is_active=True)
        state, blocked = terminal_state(request, store, terminal)
        issue = readiness(store, terminal)
        if issue and not CashierShift.objects.filter(terminal=terminal, store=store, active=True).exists():
            return JsonResponse({"error": issue}, status=409)
        if blocked and not (current_terminal_id == terminal_id and POSTerminalLease.objects.filter(
                terminal=terminal, user=request.user, session_key=session_key, expires_at__gt=timezone.now()).exists()):
            return JsonResponse({"error": state}, status=409)
        lease, acquired = acquire_terminal(
            terminal_id=terminal.pk,
            user=request.user,
            session_key=session_key,
        )
    except (ValueError, TypeError, AttributeError, json.JSONDecodeError, POSTerminal.DoesNotExist):
        return JsonResponse({"error": "Please select an available POS terminal."}, status=400)
    except TerminalLeaseError as exc:
        return JsonResponse({"error": str(exc)}, status=409)

    from .pickups import allowed
    scope = getattr(request, "shift_workspace", None)
    collect = bool(scope and allowed(request.user, store.business_entity, scope))
    request.session["pos_terminal_id"] = terminal.pk
    request.session["pos_terminal_token"] = str(lease.token)
    return JsonResponse({
        "ok": True,
        "acquired": acquired,
        "terminal": {"id": terminal.pk, "code": terminal.code, "name": terminal.name},
        "collection_url": reverse("sales:drawer_pickup", args=[terminal.pk]) if collect else None,
        "invoice": issue, "printer": terminal.printer_settings(),
        "token": str(lease.token),
        "expires_at": lease.expires_at.isoformat(),
    })


@personnel_or_legacy(access_required(USE_POS))
@require_POST
def api_terminal_heartbeat(request):
    store, session_key = _terminal_context(request)
    try:
        data = json.loads(request.body or "{}")
        terminal_id = int(data.get("terminal_id"))
        token = str(data.get("token") or "")
        terminal = POSTerminal.objects.get(pk=terminal_id, store=store, is_active=True)
        lease = renew_terminal_lease(
            terminal_id=terminal.pk,
            user=request.user,
            session_key=session_key,
            token=token,
        )
    except (ValueError, TypeError, AttributeError, json.JSONDecodeError, POSTerminal.DoesNotExist):
        return JsonResponse({"error": "Invalid terminal session."}, status=400)
    except TerminalLeaseError as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    response = {"ok": True, "expires_at": lease.expires_at.isoformat(), "invoice": readiness(store, terminal)}
    if hasattr(request, "pos_revision"):
        from .shifts import reconciling
        row = CashierShift.objects.filter(store=store, terminal=terminal, active=True).first()
        from .pickups import live
        job = live(terminal)
        response.update(pickup=job.pk if job else None, waiting=bool(job and job.waiting_for_collector),
                        paused=bool(job and job.accepted_at))
        response.update(shift=row.pk if row else None, closing=reconciling(row))
    return JsonResponse(response)


@personnel_or_legacy(access_required(USE_POS))
@require_POST
def api_terminal_release(request):
    store, session_key = _terminal_context(request)
    try:
        data = json.loads(request.body or "{}")
        terminal_id = int(data.get("terminal_id"))
        token = str(data.get("token") or "")
        terminal = POSTerminal.objects.get(pk=terminal_id, store=store)
    except (ValueError, TypeError, AttributeError, json.JSONDecodeError, POSTerminal.DoesNotExist):
        return JsonResponse({"error": "Invalid terminal session."}, status=400)

    if hasattr(request, "pos_revision") and CashierShift.objects.filter(
            terminal=terminal, store=store, cashier=request.user, active=True).exists():
        return JsonResponse({"error": "Close your active shift before switching terminals."}, status=409)
    released = release_terminal(
        terminal_id=terminal.pk,
        user=request.user,
        session_key=session_key,
        token=token,
    )
    if released:
        request.session.pop("pos_terminal_id", None)
        request.session.pop("pos_terminal_token", None)
    return JsonResponse({"ok": released})
