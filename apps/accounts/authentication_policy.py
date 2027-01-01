"""Pure OTP policy evaluation; no live login enforcement yet."""
from enum import IntEnum

from django.core.exceptions import ImproperlyConfigured


class OTPPolicy(IntEnum):
    OPTIONAL = 1
    REQUIRED = 2


def effective_policy(*, role):
    """Only ordinary personnel may opt out; unknown roles fail closed."""
    return OTPPolicy.OPTIONAL if role == "user" else OTPPolicy.REQUIRED


def requires_otp(policy, *, opted_in=False):
    if policy is OTPPolicy.OPTIONAL:
        return opted_in is not False
    return True


def validate_test_bypass(*, app_env, raw_value="false", debug=False):
    """Accept bypass only in explicitly nonproduction debug environments.

    Deployment settings must call this at startup, before authentication.
    """
    if not isinstance(raw_value, str) or raw_value.strip().lower() not in {"true", "false"}:
        raise ImproperlyConfigured("OTP_TEST_BYPASS must be true or false.")
    enabled = raw_value.strip().lower() == "true"
    if enabled and (app_env not in {"development", "test"} or debug is not True):
        raise ImproperlyConfigured("OTP_TEST_BYPASS requires a development or test debug environment.")
    return enabled
