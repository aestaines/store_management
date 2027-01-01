"""OTP verification controller, intentionally not registered until integration review."""
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.http import HttpResponseRedirect
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods
from django.views.decorators.debug import sensitive_post_parameters

from .otp_verify_actions import cancel_pending, resend_pending, verify_pending
from .otp_verify_context import verification_context
from .otp_session import establish_verified_session


@never_cache
@csrf_protect
@sensitive_post_parameters("code")
@require_http_methods(["GET", "POST"])
def verify_login(request):
    if request.user.is_authenticated:
        return redirect("accounts:profile")
    context = verification_context(request)
    if context is None:
        cancel_pending(request)
        return redirect("accounts:login")
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "cancel":
            cancel_pending(request)
            return redirect("accounts:login")
        try:
            if action == "verify":
                user = verify_pending(request, request.POST.get("code", ""))
                if user is not None:
                    establish_verified_session(request, user)
                    # Use the existing role-aware default; never trust a POST next URL.
                    from .views import LoginView
                    landing = LoginView()
                    landing.setup(request)
                    return HttpResponseRedirect(landing.get_default_redirect_url())
                error = "Verification failed. Check your code or request another."
            elif action == "resend":
                if resend_pending(request):
                    return redirect("accounts:otp_verify")
                error = "Unable to resend a code. Please wait and try again."
            else:
                return render(request, "accounts/otp_verify.html", {**context, "error": "Invalid request."}, status=400)
        except PermissionDenied:
            cancel_pending(request)
            return redirect("accounts:login")
        context = verification_context(request)
        if context is None:
            cancel_pending(request)
            return redirect("accounts:login")
        context["error"] = error
    return render(request, "accounts/otp_verify.html", context)
