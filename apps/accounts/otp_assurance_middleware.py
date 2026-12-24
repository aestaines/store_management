"""Session assurance enforcement; register only with secure login activation."""
from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.utils.cache import add_never_cache_headers

from .otp_assurance import session_assurance


class OTPAssuranceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(settings, "OTP_LOGIN_INTEGRATION_ENABLED", False):
            return self.get_response(request)
        if request.user.is_authenticated and session_assurance(request) is None:
            logout(request)
            if request.method in ("GET", "HEAD"):
                response = redirect("accounts:login")
            else:
                response = HttpResponseForbidden("Your session requires reauthentication.")
            add_never_cache_headers(response)
            return response
        return self.get_response(request)
