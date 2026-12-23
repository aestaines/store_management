"""Internal final session establishment; caller must supply OTP-verified user."""
import hmac

from django.conf import settings
from django.contrib.auth import login
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from .models import User
from .otp_preauth import credential_digest, clear_preauth

ASSURANCE_KEY = "login_assurance_v1"


@transaction.atomic
def establish_verified_session(request, verified_user):
    """Call only with the successful result of verify_pending, never form input."""
    if request.user.is_authenticated or verified_user is None:
        raise PermissionDenied("Invalid authentication context.")
    backend = "django.contrib.auth.backends.ModelBackend"
    if backend not in settings.AUTHENTICATION_BACKENDS:
        raise PermissionDenied("Authentication backend unavailable.")
    user = User.objects.select_for_update().filter(pk=verified_user.pk, is_active=True).first()
    if user is None or not user.has_usable_password() or not hmac.compare_digest(
        credential_digest(user), credential_digest(verified_user)
    ):
        raise PermissionDenied("Authentication context changed.")
    clear_preauth(request)
    request.session.pop(ASSURANCE_KEY, None)
    login(request, user, backend=backend)
    request.session[ASSURANCE_KEY] = {
        "method": "email_otp",
        "user_id": user.pk,
        "verified_at": int(timezone.now().timestamp()),
        "credential_digest": credential_digest(user),
    }
    return user
