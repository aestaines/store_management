"""Internal challenge issuance; not a public login or resend endpoint."""
from datetime import timedelta
import hashlib
import hmac

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from .models import OTPChallenge, User
from .otp_preauth import credential_digest
from .otp_purposes import OTPPurpose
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
def issue_challenge(*, user_id, binding, purpose=OTPPurpose.LOGIN):
    """Caller must establish password proof and enforce aggregate rate limits.

    Returns (challenge, plaintext code) for immediate delivery only.
    Never expose this service directly as an HTTP endpoint.
    """
    if type(user_id) is not int or not 0 < user_id < 2**63:
        raise PermissionDenied("Invalid account.")
    if not isinstance(purpose, OTPPurpose):
        raise ValueError("Unsupported OTP purpose.")
    digest = binding_digest(binding)
    user = User.objects.select_for_update().filter(pk=user_id, is_active=True).first()
    if user is None or not user.email or not user.has_usable_password():
        raise PermissionDenied("Account cannot receive verification.")
    now = timezone.now()
    # Completed verification must not block a fresh security operation.
    # Unconsumed challenges retain the account-wide resend cooldown.
    # Aggregate account and IP issuance limits remain enforced.
    recent = OTPChallenge.objects.filter(
        user=user,
        consumed_at__isnull=True,
        resend_after__gt=now,
    )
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
        credential_digest=credential_digest(user),
        purpose=purpose.value,
        expires_at=now + timedelta(seconds=CODE_TTL_SECONDS),
        resend_after=now + timedelta(seconds=RESEND_COOLDOWN_SECONDS),
    )
    return challenge, code


@transaction.atomic
def verify_challenge(*, user_id, challenge_id, binding, code, purpose=OTPPurpose.LOGIN):
    """Consume a delivered challenge once; caller enforces aggregate rate limits.

    Return False rather than raising on a wrong code so failed attempts commit.
    This is not itself authorization to establish an authenticated session.
    """
    from .otp_crypto import MAX_ATTEMPTS, matches_code

    if not isinstance(purpose, OTPPurpose):
        return False

    if type(user_id) is not int or not 0 < user_id < 2**63:
        return False
    if not isinstance(challenge_id, str) or len(challenge_id) != 43:
        return False
    try:
        digest = binding_digest(binding)
    except ValueError:
        return False
    user = User.objects.select_for_update().filter(pk=user_id, is_active=True).first()
    if user is None or not user.has_usable_password():
        return False
    challenge = OTPChallenge.objects.select_for_update().filter(pk=challenge_id, user=user).first()
    if (challenge is None or challenge.purpose != purpose.value
            or not hmac.compare_digest(challenge.session_binding_digest, digest)):
        return False
    now = timezone.now()
    if (
        challenge.delivered_at is None
        or challenge.consumed_at is not None
        or challenge.invalidated_at is not None
        or challenge.expires_at <= now
        or challenge.failed_attempts >= MAX_ATTEMPTS
    ):
        return False
    if not hmac.compare_digest(challenge.credential_digest, credential_digest(user)):
        challenge.invalidated_at = now
        challenge.save(update_fields=["invalidated_at"])
        return False
    if not matches_code(challenge_id=challenge.pk, user_id=user.pk, code=code, digest=challenge.code_digest):
        challenge.failed_attempts += 1
        if challenge.failed_attempts >= MAX_ATTEMPTS:
            challenge.invalidated_at = now
        challenge.save(update_fields=["failed_attempts", "invalidated_at"])
        return False
    challenge.consumed_at = now
    challenge.save(update_fields=["consumed_at"])
    return True
