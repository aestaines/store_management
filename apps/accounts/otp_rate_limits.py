"""Database-backed fixed-window throttling for internal OTP entry points."""
from datetime import timedelta
import hashlib
import hmac
import ipaddress

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import OTPRateLimit

WINDOW = timedelta(minutes=15)
LIMITS = {"issue": (5, 30), "verify": (10, 60), "preference": (5, 30)}


def bucket_key(action, scope, identity):
    payload = f"aesbizniz/otp-rate/v1:{action}:{scope}:{identity}".encode("ascii")
    return hmac.new(settings.SECRET_KEY.encode("utf-8"), payload, hashlib.sha256).hexdigest()


@transaction.atomic
def allow_request(*, action, user_id, client_ip):
    """Reserve one attempt in both buckets, even if one bucket denies it.

    Caller must supply a trusted client IP, not an arbitrary forwarded header.
    Database failures propagate; callers must fail closed.
    """
    if not isinstance(action, str) or action not in LIMITS:
        return False
    if type(user_id) is not int or not 0 < user_id < 2**63:
        return False
    if not isinstance(client_ip, str) or "%" in client_ip:
        return False
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    account_limit, ip_limit = LIMITS[action]
    buckets = sorted([
        (bucket_key(action, "account", user_id), account_limit),
        (bucket_key(action, "ip", address.compressed), ip_limit),
    ])
    now = timezone.now()
    allowed = True
    for key, limit in buckets:
        bucket, _ = OTPRateLimit.objects.select_for_update().get_or_create(
            pk=key, defaults={"window_started_at": now, "expires_at": now + WINDOW},
        )
        if bucket.expires_at <= now:
            bucket.window_started_at = now
            bucket.expires_at = now + WINDOW
            bucket.count = 0
        if bucket.count >= limit:
            allowed = False
        else:
            bucket.count += 1
        bucket.save(update_fields=["window_started_at", "expires_at", "count"])
    return allowed
