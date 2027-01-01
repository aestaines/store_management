"""Explicit internal OTP purposes; never derive email copy from request input."""
from dataclasses import dataclass
from enum import Enum


class OTPPurpose(str, Enum):
    LOGIN = "login"
    DISABLE_OTP = "disable_otp"


@dataclass(frozen=True)
class OTPEmailCopy:
    subject: str
    heading: str
    instruction: str


_COPY = {
    OTPPurpose.LOGIN: OTPEmailCopy(
        "AESBizNiz sign-in verification",
        "Verify your sign-in",
        "Use the verification code below to sign in to your AESBizNiz account.",
    ),
    OTPPurpose.DISABLE_OTP: OTPEmailCopy(
        "AESBizNiz security change verification",
        "Confirm your security change",
        "Use this code only if you requested to disable email OTP protection for your AESBizNiz account.",
    ),
}


def email_copy(purpose):
    if not isinstance(purpose, OTPPurpose):
        raise ValueError("Unsupported OTP purpose.")
    return _COPY[purpose]
