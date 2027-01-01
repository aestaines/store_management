"""Internal password-proven session establishment, never an OTP assertion."""
from django.conf import settings
from django.contrib.auth import login
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from .models import User
from .otp_login import decide_login, LoginDecision
from .otp_preauth import clear_preauth, credential_digest
from .otp_session import ASSURANCE_KEY


@transaction.atomic
def establish_password_session(request, password_authenticated_user):
    """Caller must supply the result of successful Django password authentication."""
    if request.user.is_authenticated or not password_authenticated_user.is_authenticated:
        raise PermissionDenied("Invalid authentication context.")
    user = User.objects.select_for_update().filter(pk=password_authenticated_user.pk, is_active=True).first()
    if user is None:
        raise PermissionDenied("Account unavailable.")
    decision = decide_login(password_authenticated_user)
    if decision not in (LoginDecision.PASSWORD_ONLY, LoginDecision.DEVELOPMENT_BYPASS):
        raise PermissionDenied("Additional verification required.")
    backend = getattr(password_authenticated_user, "backend", None)
    if backend != "django.contrib.auth.backends.ModelBackend" or backend not in settings.AUTHENTICATION_BACKENDS:
        raise PermissionDenied("Authentication backend unavailable.")
    clear_preauth(request)
    request.session.pop(ASSURANCE_KEY, None)
    login(request, user, backend=backend)
    request.session[ASSURANCE_KEY] = {
        "method": decision.value,
        "user_id": user.pk,
        "verified_at": int(timezone.now().timestamp()),
        "credential_digest": credential_digest(user),
    }
    return user
