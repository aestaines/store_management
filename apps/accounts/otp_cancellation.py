"""Invalidate only the challenge belonging to the supplied account and binding."""
import hmac

from django.db import transaction
from django.utils import timezone

from .models import OTPChallenge, User
from .otp_challenges import binding_digest


@transaction.atomic
def invalidate_challenge(*, user_id, challenge_id, binding):
    if type(user_id) is not int or not 0 < user_id < 2**63:
        return False
    if not isinstance(challenge_id, str) or len(challenge_id) != 43:
        return False
    try:
        digest = binding_digest(binding)
    except ValueError:
        return False
    # Match the account-then-challenge lock order used by verification.
    user = User.objects.select_for_update().filter(pk=user_id).first()
    if user is None:
        return False
    challenge = OTPChallenge.objects.select_for_update().filter(
        pk=challenge_id, user=user,
    ).first()
    if challenge is None or not hmac.compare_digest(challenge.session_binding_digest, digest):
        return False
    if challenge.consumed_at is not None or challenge.invalidated_at is not None:
        return False
    challenge.invalidated_at = timezone.now()
    challenge.save(update_fields=["invalidated_at"])
    return True
