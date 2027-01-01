"""Derive a distinct challenge binding for disabling personal email OTP."""
import hashlib
import hmac
import re

from django.conf import settings

from .otp_preauth import credential_digest


def disable_otp_binding(*, user, session_key, nonce):
    """Bind a step-up challenge to its purpose, session, actor and credentials.

    The nonce must be generated server-side and retained in the session.
    This helper does not establish authorization or verify a challenge.
    """
    if not user.is_authenticated or not user.is_active:
        raise ValueError("Active authenticated account required.")
    if not isinstance(session_key, str) or not 1 <= len(session_key) <= 128:
        raise ValueError("Invalid session key.")
    if not isinstance(nonce, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", nonce):
        raise ValueError("Invalid step-up nonce.")
    payload = (
        f"aesbizniz/otp-stepup/disable/v1:{user.pk}:"
        f"{credential_digest(user)}:{session_key}:{nonce}"
    ).encode("utf-8")
    return hmac.new(settings.SECRET_KEY.encode("utf-8"), payload, hashlib.sha256).hexdigest()
