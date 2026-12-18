"""Invite a new login for exactly one business. Existing users use the appointment selector."""
from datetime import timedelta
import hashlib
import secrets
from smtplib import SMTPException

from django import forms
from django.contrib import messages
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import PermissionDenied
from .branded_email import send_branded_email as send_mail
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from apps.audit_logs import services as audit
from apps.core.decorators import access_required
from apps.core.forms import BootstrapFormMixin
from apps.stores.models import BusinessEntity
from .business_access import add_business_administrator, can_manage_business_administrators
from .models import AdministratorInvitation, User


class InviteForm(BootstrapFormMixin, forms.Form):
    email = forms.EmailField(label="New administrator’s email", max_length=254)


class RegistrationForm(BootstrapFormMixin, UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name")


def _business(actor, pk, *, lock=False):
    businesses = BusinessEntity.objects.filter(is_active=True)
    if lock:
        businesses = businesses.select_for_update()
    business = get_object_or_404(businesses, pk=pk)
    if not can_manage_business_administrators(actor, business):
        raise PermissionDenied
    return business


def _log(invitation, actor, action, message):
    audit.record(action, "accounts", user=actor, instance=invitation,
                 new={"business_entity_id": invitation.business_id, "invited_by": invitation.invited_by_id},
                 message=message)


def _digest(code):
    return hashlib.sha256(code.encode()).hexdigest()


@access_required()
@require_http_methods(["GET", "POST"])
def invite(request, pk):
    business = _business(request.user, pk)
    form = InviteForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].lower()
        code = secrets.token_urlsafe(32)
        try:
            with transaction.atomic():
                business = _business(request.user, pk, lock=True)
                pending = AdministratorInvitation.objects.filter(business=business, email=email)
                pending.filter(expires_at__lte=timezone.now()).delete()
                if pending.exists():
                    form.add_error("email", "An invitation is pending. Cancel it before sending another.")
                else:
                    invitation = AdministratorInvitation.objects.create(
                        business=business, invited_by=request.user, email=email,
                        code_hash=_digest(code), expires_at=timezone.now() + timedelta(hours=24),
                    )
                    _log(invitation, request.user, audit.Action.CREATE, "Business administrator invited.")
                    url = request.build_absolute_uri(reverse("accounts:accept_administrator"))
                    sent = send_mail(
                        "Business administrator invitation",
                        f"You have been invited to administer {business.registered_name}.\n"
                        f"Open {url} and enter this private code within 24 hours:\n{code}\n"
                        "If you already have a login, contact the owner to use the existing account process. "
                        "If you did not expect this invitation, ignore it.",
                        email, action_url=url, action_label="Accept Invitation",
                    )
                    if not sent:
                        raise SMTPException()
        except (OSError, SMTPException):
            form.add_error(None, "Email delivery failed. Check mail settings and try again.")
        if not form.errors:
            messages.success(request, "Invitation sent. After acceptance, use Manage permissions to assign duties.")
            return redirect("stores:business_administrators", pk=pk)
    return render(request, "accounts/invite_administrator.html", {"form": form, "entity": business})


@access_required()
@require_POST
@transaction.atomic
def cancel(request, pk, invite_pk):
    business = _business(request.user, pk, lock=True)
    invitation = get_object_or_404(AdministratorInvitation.objects.select_for_update(),
                                   business=business, pk=invite_pk)
    _log(invitation, request.user, audit.Action.UPDATE, "Business administrator invitation cancelled.")
    invitation.delete()
    messages.success(request, "Invitation cancelled.")
    return redirect("stores:business_administrators", pk=pk)


@never_cache
@sensitive_post_parameters("code", "password1", "password2")
@require_http_methods(["GET", "POST"])
def accept(request):
    template = "accounts/accept_administrator.html"
    if request.user.is_authenticated:
        return render(request, template, {"signed_in": True})
    if request.method == "GET":
        return render(request, template)

    code = request.POST.get("code", "").strip()
    digest = _digest(code)
    lookup = AdministratorInvitation.objects.filter(code_hash=digest)
    business_id = lookup.values_list("business_id", flat=True).first()
    invalid = "This code is invalid, expired or no longer available."
    if business_id is None:
        return render(request, template, {"error": invalid}, status=400)
    try:
        with transaction.atomic():
            business = get_object_or_404(BusinessEntity.objects.select_for_update(), pk=business_id, is_active=True)
            invitation = lookup.select_for_update().filter(business=business, expires_at__gt=timezone.now()).first()
            if not invitation:
                return render(request, template, {"error": invalid}, status=400)
            actor = User.objects.select_for_update().get(pk=invitation.invited_by_id)
            if not can_manage_business_administrators(actor, business):
                raise PermissionDenied
            if User.objects.filter(email__iexact=invitation.email).exists():
                return render(request, template, {
                    "error": "This email already has a login. Ask the owner to appoint your existing account."
                }, status=400)
            registering = request.POST.get("action") == "register"
            form = RegistrationForm(request.POST if registering else None, instance=User(email=invitation.email))
            if registering and form.is_valid():
                user = form.save()
                add_business_administrator(actor=actor, business_entity=business, user=user)
                _log(invitation, user, audit.Action.UPDATE, "Administrator accepted invitation and created login.")
                invitation.delete()
                messages.success(request, "Account created. Log in to open Business Users.")
                return redirect("accounts:login")
    except IntegrityError:
        return render(request, template, {"error": "Account creation failed. Check your login details and retry."},
                      status=400)
    return render(request, template, {"form": form, "entity": business, "code": code})
