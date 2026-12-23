"""Read-only assurance validation; not yet enforced by middleware."""
import hmac

from django.conf import settings
from django.utils import timezone

from .account_otp import account_policy
from .authentication_policy import requires_otp
from .models import User
from .otp_preauth import credential_digest
from .otp_session import ASSURANCE_KEY


def session_assurance(request):
    """Return a recognized current assurance method, or None (fail closed)."""
    actor = request.user
    if not actor.is_authenticated or not actor.is_active:
        return None
    user = User.objects.filter(pk=actor.pk, is_active=True).first()
    if user is None or not user.has_usable_password():
        return None
    record = request.session.get(ASSURANCE_KEY)
    if not isinstance(record, dict) or type(record.get("user_id")) is not int or record["user_id"] != user.pk:
        return None
    digest = record.get("credential_digest")
    timestamp = record.get("verified_at")
    now = int(timezone.now().timestamp())
    if (not isinstance(digest, str) or len(digest) != 64 or not digest.isascii()
            or not hmac.compare_digest(digest, credential_digest(user))
            or type(timestamp) is not int or not 0 <= now - timestamp < settings.SESSION_COOKIE_AGE):
        return None
    method = record.get("method")
    required = requires_otp(account_policy(user), opted_in=user.otp_enabled)
    if method == "email_otp":
        return method
    if method == "password_only" and not required:
        return method
    if method == "development_bypass" and settings.OTP_TEST_BYPASS:
        return method
    return None
