"""Internal OTP orchestration, not an authentication or HTTP endpoint.

Callers must establish and revalidate password proof, account state and
session binding before calling. A successful verification alone is not login.
"""
from django.core.exceptions import PermissionDenied
from django.db import transaction

from .otp_challenges import issue_challenge, verify_challenge
from .otp_delivery import deliver_challenge
from .otp_rate_limits import allow_request


def _require_autocommit():
    if not transaction.get_autocommit():
        raise RuntimeError("OTP orchestration requires independent transactions.")


def request_code(*, user_id, binding, client_ip):
    """Return the delivered challenge ID or None; never return plaintext OTP."""
    _require_autocommit()
    if not allow_request(action="issue", user_id=user_id, client_ip=client_ip):
        return None
    try:
        challenge, code = issue_challenge(user_id=user_id, binding=binding)
    except (PermissionDenied, ValueError):
        return None
    if not deliver_challenge(user_id=user_id, challenge_id=challenge.pk, code=code):
        return None
    return challenge.pk


def submit_code(*, user_id, challenge_id, binding, code, client_ip):
    """Reserve a verification attempt before checking the bound challenge."""
    _require_autocommit()
    if not allow_request(action="verify", user_id=user_id, client_ip=client_ip):
        return False
    return verify_challenge(
        user_id=user_id, challenge_id=challenge_id, binding=binding, code=code,
    )
