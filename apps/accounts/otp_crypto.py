"""Email OTP primitives; challenge persistence and rate limiting are separate."""
import hashlib
import hmac
import re
import secrets

from django.conf import settings

CODE_TTL_SECONDS = 300
RESEND_COOLDOWN_SECONDS = 60
MAX_ATTEMPTS = 5


def generate_code():
    return f"{secrets.randbelow(1_000_000):06d}"


def generate_challenge_id():
    return secrets.token_urlsafe(32)


def code_digest(*, challenge_id, user_id, code):
    if not isinstance(code, str) or re.fullmatch(r"[0-9]{6}", code) is None:
        raise ValueError("Invalid OTP format.")
    if not isinstance(challenge_id, str) or re.fullmatch(r"[A-Za-z0-9_-]{43}", challenge_id) is None:
        raise ValueError("Invalid challenge identifier.")
    if type(user_id) is not int or user_id <= 0:
        raise ValueError("Invalid account identifier.")
    key = hmac.new(settings.SECRET_KEY.encode("utf-8"), b"aesbizniz/email-otp/v1", hashlib.sha256).digest()
    payload = f"{challenge_id}:{user_id}:{code}".encode("ascii")
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def matches_code(*, challenge_id, user_id, code, digest):
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        return False
    try:
        candidate = code_digest(challenge_id=challenge_id, user_id=user_id, code=code)
    except ValueError:
        return False
    return hmac.compare_digest(candidate, digest)
