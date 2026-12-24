"""Personal OTP preference controller; not routed until enforcement is ready."""
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect
from django.contrib import messages
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from .otp_assurance import session_assurance
from .otp_preferences import update_otp_preference
from .otp_client_ip import resolve_client_ip
from .otp_rate_limits import allow_request


@never_cache
@login_required
@csrf_protect
@sensitive_post_parameters("current_password")
@require_POST
def change_preference(request):
    value = request.POST.get("enabled")
    if value not in ("true", "false"):
        raise PermissionDenied("Invalid preference.")
    assurance = session_assurance(request)
    if assurance is None:
        raise PermissionDenied("Reauthentication required.")
    # Never let a password-only or development-bypass session disable OTP.
    if value == "false" and assurance != "email_otp":
        raise PermissionDenied("Verified email authentication required.")
    client_ip = resolve_client_ip(request)
    if client_ip is None or not allow_request(
        action="preference", user_id=request.user.pk, client_ip=client_ip,
    ):
        raise PermissionDenied("Unable to change login security. Try again later.")
    try:
        changed = update_otp_preference(
            actor=request.user,
            enabled=value == "true",
            current_password=request.POST.get("current_password", ""),
        )
    except ValidationError:
        messages.error(request, "Unable to change login security. Check your current password.")
        return redirect("accounts:profile")
    if changed:
        logout(request)
        return redirect("accounts:login")
    return redirect("accounts:profile")
