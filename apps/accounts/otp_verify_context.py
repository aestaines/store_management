"""Read-only verification page context; never establishes authentication."""
from django.utils import timezone

from .models import OTPChallenge
from .otp_challenges import binding_digest
from .otp_preauth import current_preauth
import hmac


def mask_email(email):
    local, separator, domain = email.rpartition("@")
    if not separator or not local or not domain:
        return "Your registered email"
    return f"{local[0]}•••@{domain}"


def verification_context(request):
    pending = current_preauth(request)
    if pending is None:
        return None
    user, context = pending
    challenge_id = context.get("challenge_id")
    if not isinstance(challenge_id, str) or len(challenge_id) != 43:
        return None
    challenge = OTPChallenge.objects.filter(pk=challenge_id, user_id=user.pk).first()
    if challenge is None or challenge.consumed_at is not None:
        return None
    if not hmac.compare_digest(challenge.session_binding_digest, binding_digest(context["binding"])):
        return None
    now = timezone.now()
    return {
        "masked_email": mask_email(user.email),
        "expires_at": challenge.expires_at,
        "can_resend": now >= challenge.resend_after,
        "can_verify": (
            challenge.delivered_at is not None
            and challenge.invalidated_at is None
            and challenge.expires_at > now
            and challenge.failed_attempts < 5
        ),
    }
