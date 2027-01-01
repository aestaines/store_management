"""Internal login-start service; intentionally not exposed as a URL yet."""
from django.core.exceptions import PermissionDenied

from .otp_client_ip import resolve_client_ip
from .otp_engine import request_code
from .otp_login import decide_login, LoginDecision
from .otp_preauth import begin_preauth, clear_preauth, current_preauth, KEY


def start_login(request, password_authenticated_user):
    """Return a login decision; never authenticate the browser here.

    Caller must supply a user from a valid authentication form.
    OTP_REQUIRED means a delivered challenge is pending, not login success.
    """
    clear_preauth(request)
    if request.user.is_authenticated:
        raise PermissionDenied("Invalid login context.")
    decision = decide_login(password_authenticated_user)
    if decision is not LoginDecision.OTP_REQUIRED:
        return decision
    ip = resolve_client_ip(request)
    if ip is None:
        raise PermissionDenied("Verification unavailable.")
    context = begin_preauth(request, password_authenticated_user)
    try:
        challenge_id = request_code(
            user_id=context["user_id"], binding=context["binding"], client_ip=ip,
        )
        if not challenge_id or current_preauth(request) is None:
            raise PermissionDenied("Verification unavailable.")
        context["challenge_id"] = challenge_id
        request.session[KEY] = context
    except Exception:
        clear_preauth(request)
        raise
    return decision
