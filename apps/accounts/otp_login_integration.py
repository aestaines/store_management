"""Staged integration for Django's password-authenticated login form."""
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.http import HttpResponseRedirect

from .otp_login import LoginDecision
from .otp_login_start import start_login
from .otp_password_session import establish_password_session


def complete_login_form(view, form):
    """Called only after a valid AuthenticationForm; never fall back on failure."""
    request = view.request
    actor = form.get_user()
    try:
        decision = start_login(request, actor)
        if decision is LoginDecision.OTP_REQUIRED:
            return redirect("accounts:otp_verify")
        if decision not in (LoginDecision.PASSWORD_ONLY, LoginDecision.DEVELOPMENT_BYPASS):
            raise PermissionDenied("Unsupported authentication decision.")
        establish_password_session(request, actor)
    except PermissionDenied:
        form.add_error(None, "Unable to complete sign-in. Please try again.")
        return view.form_invalid(form)
    return HttpResponseRedirect(view.get_success_url())
