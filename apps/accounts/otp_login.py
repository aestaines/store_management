"""Password-authenticated login decision adapter; no session authentication."""
from enum import Enum

from django.conf import settings
from django.core.exceptions import PermissionDenied

from .account_otp import account_policy
from .authentication_policy import requires_otp
from .models import User
from .otp_preauth import credential_digest
import hmac


class LoginDecision(Enum):
    PASSWORD_ONLY = "password_only"
    OTP_REQUIRED = "otp_required"
    DEVELOPMENT_BYPASS = "development_bypass"


def decide_login(password_authenticated_user):
    """Only accept a user returned by successful password authentication.

    Re-read account state and reject credentials changed since authentication.
    The caller must revalidate again at final session establishment.
    """
    actor = password_authenticated_user
    if not actor.is_authenticated or not actor.is_active:
        raise PermissionDenied("Invalid authentication context.")
    user = User.objects.filter(pk=actor.pk, is_active=True).first()
    if user is None or not user.has_usable_password():
        raise PermissionDenied("Account unavailable.")
    if not hmac.compare_digest(credential_digest(actor), credential_digest(user)):
        raise PermissionDenied("Authentication context changed.")
    required = requires_otp(account_policy(user), opted_in=user.otp_enabled)
    if not required:
        return LoginDecision.PASSWORD_ONLY
    if settings.OTP_TEST_BYPASS:
        return LoginDecision.DEVELOPMENT_BYPASS
    return LoginDecision.OTP_REQUIRED
