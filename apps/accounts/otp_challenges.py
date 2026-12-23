"""Internal challenge issuance; not a public login or resend endpoint."""
from datetime import timedelta
import hashlib
import hmac

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from .models import OTPChallenge, User
from .otp_crypto import (
    CODE_TTL_SECONDS, RESEND_COOLDOWN_SECONDS, code_digest,
    generate_challenge_id, generate_code,
)


def binding_digest(binding):
    if not isinstance(binding, str) or not 32 <= len(binding) <= 256:
        raise ValueError("Invalid pre-authentication binding.")
    key = hmac.new(settings.SECRET_KEY.encode("utf-8"), b"aesbizniz/otp-binding/v1", hashlib.sha256).digest()
    return hmac.new(key, binding.encode("utf-8"), hashlib.sha256).hexdigest()


@transaction.atomic
def issue_challenge(*, user_id, binding):
    """Caller must establish password proof and enforce aggregate rate limits.

    Returns (challenge, plaintext code) for immediate delivery only.
    Never expose this service directly as an HTTP endpoint.
    """
    if type(user_id) is not int or not 0 < user_id < 2**63:
        raise PermissionDenied("Invalid account.")
    digest = binding_digest(binding)
    user = User.objects.select_for_update().filter(pk=user_id, is_active=True).first()
    if user is None or not user.email or not user.has_usable_password():
        raise PermissionDenied("Account cannot receive verification.")
    now = timezone.now()
    recent = OTPChallenge.objects.filter(user=user, resend_after__gt=now)
    if recent.exists():
        raise PermissionDenied("Please wait before requesting another code.")
    OTPChallenge.objects.filter(
        user=user, consumed_at__isnull=True, invalidated_at__isnull=True,
    ).update(invalidated_at=now)
    challenge_id = generate_challenge_id()
    code = generate_code()
    challenge = OTPChallenge.objects.create(
        id=challenge_id, user=user,
        code_digest=code_digest(challenge_id=challenge_id, user_id=user.pk, code=code),
        session_binding_digest=digest,
        expires_at=now + timedelta(seconds=CODE_TTL_SECONDS),
        resend_after=now + timedelta(seconds=RESEND_COOLDOWN_SECONDS),
    )
    return challenge, code
