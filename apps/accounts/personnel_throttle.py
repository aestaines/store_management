"""Fixed 15-minute attempt windows, shared by all application workers."""
from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from .models import PersonnelAcceptanceThrottle


@transaction.atomic
def reserve_attempt(address):
    # Never trust a client-supplied forwarding header.
    key = salted_hmac("personnel-acceptance", address or "unknown", algorithm="sha256").hexdigest()
    now = timezone.now()
    row, _ = PersonnelAcceptanceThrottle.objects.select_for_update().get_or_create(
        key=key, defaults={"expires_at": now + timedelta(minutes=15)},
    )
    if row.expires_at <= now:
        row.attempts = 0
        row.expires_at = now + timedelta(minutes=15)
    if row.attempts >= 5:
        return False
    row.attempts += 1
    row.save(update_fields=["attempts", "expires_at"])
    return True
