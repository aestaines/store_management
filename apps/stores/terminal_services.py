from datetime import timedelta
import uuid

from django.db import transaction
from django.utils import timezone

from .models import POSTerminal, POSTerminalLease


DEFAULT_TERMINAL_LEASE_SECONDS = 90


class TerminalLeaseError(Exception):
    """Raised when a terminal cannot be acquired or its lease is no longer valid."""


def acquire_terminal(*, terminal_id, user, session_key, lease_seconds=DEFAULT_TERMINAL_LEASE_SECONDS):
    """Atomically acquire a terminal, or renew the same browser session's lease."""
    if not session_key:
        raise TerminalLeaseError("Your browser session is not ready. Please refresh and try again.")

    now = timezone.now()
    expires_at = now + timedelta(seconds=lease_seconds)

    with transaction.atomic():
        terminal = (
            POSTerminal.objects.select_for_update()
            .select_related("store")
            .filter(pk=terminal_id)
            .first()
        )
        if terminal is None or not terminal.is_active or not terminal.store.is_active:
            raise TerminalLeaseError("This POS terminal is unavailable or inactive.")

        from apps.sales.models import DrawerPickup
        if DrawerPickup.objects.filter(terminal=terminal, active=True, standalone=True).exists():
            raise TerminalLeaseError("Cash collection in progress.")
        lease = POSTerminalLease.objects.select_for_update().filter(terminal=terminal).first()
        if lease and lease.expires_at > now:
            if lease.user_id != user.pk or lease.session_key != session_key:
                raise TerminalLeaseError("This POS terminal is currently in use by another session.")
            lease.last_seen_at = now
            lease.expires_at = expires_at
            lease.save(update_fields=["last_seen_at", "expires_at", "updated_at"])
            return lease, False

        token = uuid.uuid4()
        if lease:
            lease.user = user
            lease.session_key = session_key
            lease.token = token
            lease.acquired_at = now
            lease.last_seen_at = now
            lease.expires_at = expires_at
            lease.save(update_fields=[
                "user", "session_key", "token", "acquired_at",
                "last_seen_at", "expires_at", "updated_at",
            ])
        else:
            lease = POSTerminalLease.objects.create(
                terminal=terminal,
                user=user,
                session_key=session_key,
                token=token,
                acquired_at=now,
                last_seen_at=now,
                expires_at=expires_at,
            )
        return lease, True


def renew_terminal_lease(*, terminal_id, user, session_key, token,
                         lease_seconds=DEFAULT_TERMINAL_LEASE_SECONDS):
    """Renew only a still-valid lease owned by this exact user and browser session."""
    now = timezone.now()
    with transaction.atomic():
        terminal = POSTerminal.objects.select_for_update().filter(pk=terminal_id).first()
        if terminal is None:
            raise TerminalLeaseError("The POS terminal no longer exists.")
        lease = POSTerminalLease.objects.select_for_update().filter(terminal=terminal).first()
        if (
            lease is None
            or lease.expires_at <= now
            or lease.user_id != user.pk
            or lease.session_key != session_key
            or str(lease.token) != str(token)
            or not terminal.is_active
            or not terminal.store.is_active
        ):
            raise TerminalLeaseError("Your POS terminal session has expired. Please select an available terminal.")
        lease.last_seen_at = now
        lease.expires_at = now + timedelta(seconds=lease_seconds)
        lease.save(update_fields=["last_seen_at", "expires_at", "updated_at"])
        return lease


def release_terminal(*, terminal_id, user, session_key, token):
    """Release a terminal only when the caller still owns its current lease."""
    with transaction.atomic():
        terminal = POSTerminal.objects.select_for_update().filter(pk=terminal_id).first()
        if terminal is None:
            return False
        lease = POSTerminalLease.objects.select_for_update().filter(terminal=terminal).first()
        if (
            lease is None
            or lease.user_id != user.pk
            or lease.session_key != session_key
            or str(lease.token) != str(token)
        ):
            return False
        lease.delete()
        return True
