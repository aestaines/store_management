"""Candidate login view; activate only after end-to-end security review."""
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.shortcuts import redirect

from .otp_login import LoginDecision
from .otp_login_start import start_login
from .otp_password_session import establish_password_session
from .otp_preauth import clear_preauth
from .views import LoginView
from .secure_login_form import SecureLoginForm


class SecureLoginView(LoginView):
    authentication_form = SecureLoginForm

    def form_valid(self, form):
        actor = form.get_user()
        try:
            decision = start_login(self.request, actor)
            if decision is LoginDecision.OTP_REQUIRED:
                return redirect("accounts:otp_verify")
            establish_password_session(self.request, actor)
        except PermissionDenied:
            clear_preauth(self.request)
            form.add_error(None, "Unable to complete sign-in. Please try again.")
            return self.form_invalid(form)
        return HttpResponseRedirect(self.get_success_url())

    def form_invalid(self, form):
        clear_preauth(self.request)
        return super().form_invalid(form)
