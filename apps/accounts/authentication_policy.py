"""Pure policy evaluation; persistence and enforcement are separate stages."""
from enum import IntEnum


class OTPPolicy(IntEnum):
    DISABLED = 0
    OPTIONAL = 1
    REQUIRED = 2


ROLE_DEFAULTS = {
    "platform": OTPPolicy.REQUIRED,
    "owner": OTPPolicy.REQUIRED,
    "administrator": OTPPolicy.REQUIRED,
    "user": OTPPolicy.OPTIONAL,
}


def effective_policy(*, role, platform=None, business=None):
    """Resolve the strongest applicable policy; unknown inputs fail closed.

    The platform argument is a trusted role-specific minimum, not user input.
    Business policies may strengthen but never weaken that minimum.
    """
    if role not in ROLE_DEFAULTS:
        return OTPPolicy.REQUIRED
    if any(value is not None and not isinstance(value, OTPPolicy)
           for value in (platform, business)):
        return OTPPolicy.REQUIRED
    minimum = ROLE_DEFAULTS[role] if platform is None else platform
    if role == "platform":
        return minimum
    return max(minimum, business if business is not None else OTPPolicy.DISABLED)


def requires_otp(policy, *, opted_in=False):
    """Optional policies honor the account preference; invalid policy fails closed."""
    if not isinstance(policy, OTPPolicy):
        return True
    return policy == OTPPolicy.REQUIRED or (policy == OTPPolicy.OPTIONAL and opted_in is True)
