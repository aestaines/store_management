"""Throttle password attempts before authentication, including unknown usernames."""
from datetime import timedelta
import hashlib
import hmac
import ipaddress
import unicodedata

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import OTPRateLimit

WINDOW = timedelta(minutes=15)
IDENTIFIER_LIMIT = 10
IP_LIMIT = 60


def _key(scope, value):
    payload = f"aesbizniz/password-rate/v1:{scope}:{value}".encode("utf-8")
    return hmac.new(settings.SECRET_KEY.encode("utf-8"), payload, hashlib.sha256).hexdigest()


@transaction.atomic
def allow_password_attempt(*, username, client_ip):
    if not isinstance(username, str) or not 1 <= len(username) <= 150:
        return False
    identifier = unicodedata.normalize("NFKC", username).strip().casefold()
    if not identifier or not isinstance(client_ip, str) or "%" in client_ip:
        return False
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    # Charge IP first, bounding new identifier buckets from a single source.
    now = timezone.now()
    for key, limit in (
        (_key("ip", address.compressed), IP_LIMIT),
        (_key("identifier", identifier), IDENTIFIER_LIMIT),
    ):
        bucket, _ = OTPRateLimit.objects.select_for_update().get_or_create(
            pk=key, defaults={"window_started_at": now, "expires_at": now + WINDOW},
        )
        if bucket.expires_at <= now:
            bucket.window_started_at = now
            bucket.expires_at = now + WINDOW
            bucket.count = 0
        if bucket.count >= limit:
            return False
        bucket.count += 1
        bucket.save(update_fields=["window_started_at", "expires_at", "count"])
    return True
