"""Candidate password form; throttle before Django authenticates credentials."""
from django.core.exceptions import ValidationError

from .forms import LoginForm
from .otp_client_ip import resolve_client_ip
from .password_rate_limits import allow_password_attempt


class SecureLoginForm(LoginForm):
    def clean(self):
        username = self.cleaned_data.get("username")
        password = self.cleaned_data.get("password")
        if username and password:
            ip = resolve_client_ip(self.request) if self.request is not None else None
            if ip is None or not allow_password_attempt(username=username, client_ip=ip):
                raise ValidationError(
                    "Unable to complete sign-in. Please try again later.",
                    code="login_unavailable",
                )
        return super().clean()
