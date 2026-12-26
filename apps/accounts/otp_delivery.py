"""Internal OTP email delivery; backend acceptance is not inbox confirmation."""
import hmac

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from .models import OTPChallenge, User
from .otp_crypto import matches_code
from .otp_preauth import credential_digest
from .otp_email_policy import otp_email_transport_allowed
from .otp_purposes import OTPPurpose, email_copy


def deliver_challenge(*, user_id, challenge_id, code):
    """Send an issued code once. Never log code or transport exception details.

    Caller must invoke outside an enclosing transaction after issuance commits.
    """
    if not transaction.get_autocommit():
        raise RuntimeError("OTP delivery requires a committed challenge.")
    with transaction.atomic():
        user = User.objects.select_for_update().filter(pk=user_id, is_active=True).first()
        if user is None or not user.email or not user.has_usable_password():
            return False
        challenge = OTPChallenge.objects.select_for_update().filter(pk=challenge_id, user=user).first()
        if challenge is None or challenge.delivery_started_at or challenge.delivered_at or challenge.consumed_at or challenge.invalidated_at:
            return False
        if challenge.expires_at <= timezone.now():
            return False
        if not matches_code(challenge_id=challenge.pk, user_id=user.pk, code=code, digest=challenge.code_digest):
            return False
        if (not hmac.compare_digest(challenge.credential_digest, credential_digest(user))
                or not otp_email_transport_allowed()):
            challenge.invalidated_at = timezone.now()
            challenge.save(update_fields=["invalidated_at"])
            return False
        try:
            copy = email_copy(OTPPurpose(challenge.purpose))
        except ValueError:
            challenge.invalidated_at = timezone.now()
            challenge.save(update_fields=["invalidated_at"])
            return False
        reserved_purpose = challenge.purpose
        challenge.delivery_started_at = timezone.now()
        challenge.save(update_fields=["delivery_started_at"])
        reserved_at = challenge.delivery_started_at
        email = user.email
        reserved_digest = credential_digest(user)
        display_name = user.display_name

    # SMTP must not hold account or challenge row locks.
    try:
        context = {"display_name": display_name, "code": code, "heading": copy.heading, "instruction": copy.instruction}
        plain = render_to_string("accounts/emails/otp.txt", context)
        html = render_to_string("accounts/emails/otp.html", context)
        message = EmailMultiAlternatives(
            subject=copy.subject, body=plain,
            from_email=settings.DEFAULT_FROM_EMAIL, to=[email],
        )
        message.attach_alternative(html, "text/html")
        sent = message.send(fail_silently=False) == 1
    except Exception:
        sent = False

    with transaction.atomic():
        user = User.objects.select_for_update().filter(pk=user_id).first()
        if user is None:
            return False
        challenge = OTPChallenge.objects.select_for_update().filter(pk=challenge_id, user=user).first()
        if (challenge is None or challenge.delivery_started_at != reserved_at
                or challenge.delivered_at or challenge.consumed_at or challenge.invalidated_at):
            return False
        now = timezone.now()
        if (not sent or challenge.purpose != reserved_purpose or challenge.expires_at <= now or not user.is_active
                or not hmac.compare_digest(reserved_digest, credential_digest(user))
                or not hmac.compare_digest(challenge.credential_digest, reserved_digest)
                or not user.has_usable_password()):
            challenge.invalidated_at = now
            challenge.save(update_fields=["invalidated_at"])
            return False
        challenge.delivered_at = now
        challenge.save(update_fields=["delivered_at"])
        return True
