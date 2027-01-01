"""Production OTP must use a reviewed real email transport."""
from django.conf import settings


SMTP_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
TEST_BACKEND = "django.core.mail.backends.locmem.EmailBackend"


def otp_email_transport_allowed():
    backend = settings.EMAIL_BACKEND
    if backend == SMTP_BACKEND:
        return True
    # In-memory delivery is only for explicitly designated test environments.
    return settings.APP_ENV == "test" and backend == TEST_BACKEND
