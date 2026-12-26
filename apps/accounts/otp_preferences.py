"""Security-sensitive preference changes; not exposed to HTTP until reviewed."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.audit_logs import services as audit
from .account_otp import account_policy
from .authentication_policy import OTPPolicy
from .models import User
from .services import terminate_sessions


@transaction.atomic
def update_otp_preference(*, actor, enabled, current_password):
    """Enable only the authenticated actor's own optional OTP preference."""
    if not getattr(actor, "is_authenticated", False):
        raise PermissionDenied("Authentication required.")
    if type(enabled) is not bool:
        raise ValidationError("Choose a valid OTP preference.")
    if not enabled:
        raise PermissionDenied("Fresh email verification required to disable OTP.")
    user = User.objects.select_for_update().filter(pk=actor.pk, is_active=True).first()
    if user is None:
        raise PermissionDenied("Inactive account.")
    if account_policy(user) is not OTPPolicy.OPTIONAL:
        raise PermissionDenied("OTP is mandatory for this account.")
    if not isinstance(current_password, str) or not user.check_password(current_password):
        raise ValidationError("Current password is incorrect.")
    if user.otp_enabled == enabled:
        return False
    old = user.otp_enabled
    user.otp_enabled = enabled
    user.save(update_fields=["otp_enabled"])
    audit.record(
        audit.Action.UPDATE, "accounts", user=user, instance=user,
        old={"otp_enabled": old}, new={"otp_enabled": enabled},
        message="Personal OTP preference changed.",
    )
    terminate_sessions(user)
    return True
