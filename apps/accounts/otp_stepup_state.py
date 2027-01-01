"""Internal state for an authenticated, purpose-bound OTP step-up."""
import hmac
import re
import secrets

from django.utils import timezone

from .account_otp import account_policy
from .authentication_policy import OTPPolicy
from .models import User
from .otp_assurance import session_assurance
from .otp_stepup_binding import disable_otp_binding

KEY = "otp_disable_stepup_v1"
TTL_SECONDS = 300


def clear_stepup(request):
    request.session.pop(KEY, None)


def eligible_user(request):
    if session_assurance(request) != "email_otp":
        return None
    user = User.objects.filter(pk=request.user.pk, is_active=True, otp_enabled=True).first()
    if user is None or account_policy(user) is not OTPPolicy.OPTIONAL:
        return None
    return user


def begin_stepup(request):
    """Internal helper; caller must first confirm password and reserve quota."""
    clear_stepup(request)
    user = eligible_user(request)
    if user is None or not request.session.session_key:
        return None
    nonce = secrets.token_urlsafe(32)
    binding = disable_otp_binding(user=user, session_key=request.session.session_key, nonce=nonce)
    state = {"user_id": user.pk, "nonce": nonce, "binding": binding,
             "started_at": int(timezone.now().timestamp())}
    request.session[KEY] = state
    return state


def current_stepup(request):
    state = request.session.get(KEY)
    user = eligible_user(request)
    if user is not None and isinstance(state, dict) and request.session.session_key:
        nonce = state.get("nonce")
        binding = state.get("binding")
        started = state.get("started_at")
        if (type(state.get("user_id")) is int and state["user_id"] == user.pk
                and isinstance(nonce, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", nonce)
                and isinstance(binding, str) and re.fullmatch(r"[0-9a-f]{64}", binding)
                and type(started) is int
                and 0 <= int(timezone.now().timestamp()) - started < TTL_SECONDS):
            expected = disable_otp_binding(user=user, session_key=request.session.session_key, nonce=nonce)
            if hmac.compare_digest(binding, expected):
                return user, state
    clear_stepup(request)
    return None
