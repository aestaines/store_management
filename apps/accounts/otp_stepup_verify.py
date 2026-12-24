"""Internal verification of a fresh OTP before disabling personal OTP."""
from django.db import transaction

from apps.audit_logs import services as audit
from .models import User
from .otp_challenges import verify_challenge
from .otp_client_ip import resolve_client_ip
from .otp_rate_limits import allow_request
from .otp_purposes import OTPPurpose
from .otp_stepup_state import clear_stepup, current_stepup
from .services import terminate_sessions


@transaction.atomic
def _consume_and_disable(request, user_id, code):
    user = User.objects.select_for_update().filter(pk=user_id, is_active=True).first()
    if user is None:
        return False
    pending = current_stepup(request)
    if pending is None or pending[0].pk != user.pk:
        return False
    state = pending[1]
    if not verify_challenge(
        user_id=user.pk, challenge_id=state.get("challenge_id"),
        binding=state["binding"], code=code, purpose=OTPPurpose.DISABLE_OTP,
    ):
        return False
    user.otp_enabled = False
    user.save(update_fields=["otp_enabled"])
    audit.record(
        audit.Action.UPDATE, "accounts", user=user, instance=user,
        old={"otp_enabled": True}, new={"otp_enabled": False},
        message="Personal OTP disabled after fresh email verification.",
    )
    terminate_sessions(user)
    return True


def verify_disable_stepup(request, code):
    """Return True on success; HTTP caller must explicitly log out.

    Reserve quota outside the update transaction. Incorrect code attempts
    commit normally; errors during the preference update roll back consumption.
    """
    if not transaction.get_autocommit():
        raise RuntimeError("Step-up verification requires autocommit.")
    pending = current_stepup(request)
    ip = resolve_client_ip(request)
    if pending is None or ip is None:
        return False
    user = pending[0]
    if not allow_request(action="verify", user_id=user.pk, client_ip=ip):
        return False
    changed = _consume_and_disable(request, user.pk, code)
    if changed:
        clear_stepup(request)
    return changed
