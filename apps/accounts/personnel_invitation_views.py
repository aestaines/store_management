"""Scoped invitation management for pending personnel."""
from smtplib import SMTPException

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.core.decorators import access_required
from .business_permission_service import has_business_permission
from .models import PersonnelInvitation, PersonnelTemporaryCredential
from .personnel_assisted import issue_temporary_credential, cancel_temporary_credential
from .personnel import personnel_for_user
from .personnel_invitations import issue_personnel_invitation, cancel_personnel_invitation
from .staff_readiness import staff_activation_readiness


@never_cache
@access_required()
@require_http_methods(["GET", "POST"])
def manage(request, pk):
    member = get_object_or_404(personnel_for_user(request.user), pk=pk)
    if not has_business_permission(request.user, member.business_entity, "staff_access.manage"):
        raise PermissionDenied
    if member.lifecycle_status != "pending":
        raise PermissionDenied
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "assisted_issue":
                secret = issue_temporary_credential(actor=request.user, membership=member)
                return render(request, "accounts/personnel_credential.html", {
                    "secret": secret, "member": member,
                    "setup_url": request.build_absolute_uri(reverse("accounts:accept_assisted")),
                })
            elif action == "assisted_cancel":
                cancel_temporary_credential(actor=request.user, membership=member)
                messages.success(request, "Temporary credential cancelled.")
            elif action == "cancel":
                cancel_personnel_invitation(actor=request.user, membership=member)
                messages.success(request, "Invitation cancelled.")
            elif action in ("send", "resend"):
                issue_personnel_invitation(actor=request.user, membership=member,
                    resend=action == "resend",
                    acceptance_url=request.build_absolute_uri(reverse("accounts:accept_personnel")))
                messages.success(request, "Invitation sent.")
            else:
                raise ValidationError("Invalid invitation action.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        except (OSError, SMTPException):
            messages.error(request, "Email delivery failed. Check mail settings and try again.")
        return redirect("accounts:personnel_invitation", pk=pk)
    invitation = PersonnelInvitation.objects.filter(membership=member).first()
    return render(request, "accounts/personnel_invitation.html", {
        "member": member, "invitation": invitation,
        "credential": PersonnelTemporaryCredential.objects.filter(membership=member).first(),
        "expired": bool(invitation and invitation.expires_at <= timezone.now()),
        "readiness": staff_activation_readiness(actor=request.user, membership=member),
    })
