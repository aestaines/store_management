"""Internal OTP actions; successful verification is not yet Django login."""
from django.core.exceptions import PermissionDenied

from .otp_cancellation import invalidate_challenge
from .otp_client_ip import resolve_client_ip
from .otp_engine import request_code, submit_code
from .otp_preauth import KEY, clear_preauth, current_preauth
from .otp_verify_context import verification_context


def _pending(request):
    pending = current_preauth(request)
    if pending is None or verification_context(request) is None:
        clear_preauth(request)
        raise PermissionDenied("Verification session unavailable.")
    ip = resolve_client_ip(request)
    if ip is None:
        raise PermissionDenied("Verification unavailable.")
    return pending, ip


def verify_pending(request, code):
    (user, context), ip = _pending(request)
    if not submit_code(user_id=user.pk, challenge_id=context["challenge_id"],
                       binding=context["binding"], code=code, client_ip=ip):
        return None
    fresh = current_preauth(request)
    clear_preauth(request)
    if fresh is None:
        raise PermissionDenied("Authentication context changed.")
    return fresh[0]


def resend_pending(request):
    (user, context), ip = _pending(request)
    challenge_id = request_code(user_id=user.pk, binding=context["binding"], client_ip=ip)
    if not challenge_id:
        return False
    if current_preauth(request) is None:
        raise PermissionDenied("Authentication context changed.")
    context["challenge_id"] = challenge_id
    request.session[KEY] = context
    return True


def cancel_pending(request):
    try:
        pending = current_preauth(request)
        if pending is not None:
            user, state = pending
            invalidate_challenge(user_id=user.pk, challenge_id=state.get("challenge_id"),
                                 binding=state.get("binding"))
    finally:
        clear_preauth(request)
