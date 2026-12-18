"""Personnel acceptance page; invitation issuance remains internal."""
from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from apps.core.forms import BootstrapFormMixin
from .personnel_throttle import reserve_attempt
from .personnel_invitations import accept_personnel_invitation


class AcceptanceForm(BootstrapFormMixin, forms.Form):
    code = forms.CharField(max_length=128, widget=forms.PasswordInput(attrs={"autocomplete": "one-time-code"}))
    password = forms.CharField(max_length=1024, strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    confirmation = forms.CharField(max_length=1024, strip=False, label="Confirm password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))


@never_cache
@sensitive_post_parameters("code", "password", "confirmation")
@csrf_protect
@require_http_methods(["GET", "POST"])
def accept(request):
    template = "accounts/accept_personnel.html"
    if request.user.is_authenticated:
        return render(request, template, {"signed_in": True})
    form = AcceptanceForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and not reserve_attempt(request.META.get("REMOTE_ADDR", "")):
        form.add_error(None, "Too many attempts. Try again in 15 minutes.")
        return render(request, template, {"form": form}, status=429)
    if request.method == "POST" and form.is_valid():
        try:
            accept_personnel_invitation(**form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Account activated. Sign in to manage your personal account.")
            return redirect("accounts:login")
    return render(request, template, {"form": form}, status=400 if request.method == "POST" else 200)
