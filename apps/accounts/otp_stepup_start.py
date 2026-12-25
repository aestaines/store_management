"""Internal initiation of a fresh OTP challenge for disabling OTP."""
from django.core.exceptions import PermissionDenied

from .otp_client_ip import resolve_client_ip
from .otp_engine import request_code
from .otp_rate_limits import allow_request
from .otp_purposes import OTPPurpose
from .otp_stepup_state import KEY, begin_stepup, clear_stepup, current_stepup, eligible_user


class OTPDisableRetryRequired(PermissionDenied):
    """Recoverable failure during authorized OTP disable initiation."""


def start_disable_stepup(request, current_password):
    clear_stepup(request)
    user = eligible_user(request)
    ip = resolve_client_ip(request)
    if user is None or ip is None:
        raise PermissionDenied("Unable to start security verification.")
    if not allow_request(action="preference", user_id=user.pk, client_ip=ip):
        raise OTPDisableRetryRequired(
            "Too many security verification attempts. Please try again later."
        )
    if not isinstance(current_password, str) or not user.check_password(current_password):
        raise OTPDisableRetryRequired(
            "Your current password is incorrect."
        )
    state = begin_stepup(request)
    if state is None:
        raise PermissionDenied("Unable to start security verification.")
    try:
        pending = current_stepup(request)
        if pending is None or pending[0].password != user.password or pending[0].email != user.email:
            raise PermissionDenied("Unable to start security verification.")
        challenge_id = request_code(user_id=user.pk, binding=state["binding"], client_ip=ip, purpose=OTPPurpose.DISABLE_OTP)
        if current_stepup(request) is None:
            raise PermissionDenied("Unable to start security verification.")
        if not challenge_id:
            raise OTPDisableRetryRequired(
                "Unable to send a verification code. Please wait and try again."
            )
        state["challenge_id"] = challenge_id
        request.session[KEY] = state
        return challenge_id
    except Exception:
        clear_stepup(request)
        raise
