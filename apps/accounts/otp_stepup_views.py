"""Candidate HTTP controllers; route only after integration review."""
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST, require_http_methods

from .otp_cancellation import invalidate_challenge
from .otp_stepup_start import OTPDisableRetryRequired, start_disable_stepup
from .otp_stepup_state import clear_stepup, current_stepup
from .otp_stepup_verify import verify_disable_stepup


@never_cache
@login_required
@csrf_protect
@sensitive_post_parameters("current_password")
@require_POST
def start_disable(request):
    try:
        start_disable_stepup(
            request, request.POST.get("current_password", "")
        )
    except OTPDisableRetryRequired as exc:
        messages.error(request, str(exc))
        return redirect("accounts:profile")
    return redirect("accounts:otp_disable_verify")


@never_cache
@login_required
@csrf_protect
@sensitive_post_parameters("code")
@require_http_methods(["GET", "POST"])
def verify_disable(request):
    if request.method == "POST" and request.POST.get("action") == "cancel":
        try:
            pending = current_stepup(request)
            if pending is not None:
                user, state = pending
                invalidate_challenge(user_id=user.pk, challenge_id=state.get("challenge_id"),
                                     binding=state.get("binding"))
        finally:
            clear_stepup(request)
        return redirect("accounts:profile")
    if current_stepup(request) is None:
        return redirect("accounts:profile")
    error = ""
    if request.method == "POST":
        if request.POST.get("action") != "verify":
            raise PermissionDenied("Invalid verification action.")
        if verify_disable_stepup(request, request.POST.get("code", "")):
            logout(request)
            return redirect("accounts:login")
        error = "Unable to verify the code. Check the code or restart verification."
    if current_stepup(request) is None:
        return redirect("accounts:profile")
    return render(request, "accounts/otp_disable_verify.html", {"error": error})
