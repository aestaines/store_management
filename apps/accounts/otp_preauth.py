"""Internal password-proven context; does not establish Django authentication."""
import hashlib
import hmac
import secrets

from django.conf import settings
from django.utils import timezone

from .models import User

KEY = "otp_preauth_v1"
TTL_SECONDS = 600


def credential_digest(user):
    payload = f"{user.pk}:{user.password}:{user.email}".encode("utf-8")
    key = hmac.new(settings.SECRET_KEY.encode("utf-8"), b"aesbizniz/otp-preauth/v1", hashlib.sha256).digest()
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def begin_preauth(request, user):
    """Only call with the user returned by successful password authentication."""
    if request.user.is_authenticated or not user.is_active or not user.has_usable_password() or not user.email:
        raise ValueError("Invalid pre-authentication account.")
    request.session.cycle_key()
    context = {
        "user_id": user.pk,
        "binding": secrets.token_urlsafe(32),
        "credential_digest": credential_digest(user),
        "started_at": int(timezone.now().timestamp()),
    }
    request.session[KEY] = context
    return context


def clear_preauth(request):
    request.session.pop(KEY, None)


def current_preauth(request):
    context = request.session.get(KEY)
    if request.user.is_authenticated or not isinstance(context, dict):
        clear_preauth(request)
        return None
    user_id = context.get("user_id")
    started = context.get("started_at")
    binding = context.get("binding")
    digest = context.get("credential_digest")
    now = int(timezone.now().timestamp())
    if (type(user_id) is not int or not 0 < user_id < 2**63
            or type(started) is not int or not 0 <= now - started < TTL_SECONDS
            or not isinstance(binding, str) or len(binding) != 43
            or not isinstance(digest, str) or len(digest) != 64 or not digest.isascii()):
        clear_preauth(request)
        return None
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if (user is None or not user.email or not user.has_usable_password()
            or not hmac.compare_digest(digest, credential_digest(user))):
        clear_preauth(request)
        return None
    return user, context
