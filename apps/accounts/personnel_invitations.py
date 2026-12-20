"""Internal personnel invitation and restricted activation services."""
from datetime import timedelta
import hashlib
import secrets
from smtplib import SMTPException

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from .branded_email import send_branded_email as send_mail
from django.db import transaction
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.stores.models import BusinessEntity
from .models import BusinessEntityStaffMembership, PersonnelInvitation, PersonnelTemporaryCredential, User
from .business_permission_service import has_business_permission
from .staff_readiness import staff_activation_readiness


def _locked_membership(actor, membership):
    entity = BusinessEntity.objects.select_for_update().get(pk=membership.business_entity_id)
    actor = User.objects.select_for_update().get(pk=actor.pk)
    if not actor.is_active or not has_business_permission(actor, entity, "staff_access.manage"):
        raise PermissionDenied
    member = BusinessEntityStaffMembership.objects.select_for_update().get(
        pk=membership.pk, business_entity=entity,
    )
    User.objects.select_for_update().get(pk=member.user_id)
    return actor, member


def _log(actor, member, message):
    audit.record(audit.Action.UPDATE, "accounts", user=actor, instance=member,
                 new={"business_entity_id": member.business_entity_id}, message=message)


@transaction.atomic
def issue_personnel_invitation(*, actor, membership, resend=False, acceptance_url=None):
    """Send a private code; public acceptance is not exposed yet."""
    actor, member = _locked_membership(actor, membership)
    if not staff_activation_readiness(actor=actor, membership=member)["configuration_ready"]:
        raise ValidationError("Personnel configuration is not ready.")
    if PersonnelTemporaryCredential.objects.filter(membership=member).exists():
        raise ValidationError("Cancel the assisted credential before sending an email invitation.")
    existing = PersonnelInvitation.objects.filter(membership=member).first()
    now = timezone.now()
    if existing and existing.expires_at > now and not resend:
        raise ValidationError("An invitation is already pending.")
    if member.invitation_last_sent_at and member.invitation_last_sent_at > now - timedelta(minutes=1):
        raise ValidationError("Wait one minute before sending another invitation.")
    code = secrets.token_urlsafe(32)
    if existing:
        existing.delete()
    invitation = PersonnelInvitation.objects.create(
        membership=member, invited_by=actor, email=member.user.email,
        code_hash=hashlib.sha256(code.encode()).hexdigest(),
        expires_at=now + timedelta(hours=24),
    )
    if not send_mail("Personnel invitation",
                     (f"Open {acceptance_url} to accept your invitation.\n" if acceptance_url else "") +
                     f"Your private personnel invitation code is: {code}\n"
                     "It expires in 24 hours. Do not share it.",
                     invitation.email, action_url=acceptance_url, action_label="Activate My Account"):
        raise SMTPException("Invitation email delivery failed.")
    member.invitation_last_sent_at = now
    member.save(update_fields=["invitation_last_sent_at"])
    _log(actor, member, "Personnel invitation renewed." if existing else "Personnel invitation issued.")
    return invitation


@transaction.atomic
def cancel_personnel_invitation(*, actor, membership):
    actor, member = _locked_membership(actor, membership)
    deleted, _ = PersonnelInvitation.objects.filter(membership=member).delete()
    if deleted:
        _log(actor, member, "Personnel invitation cancelled.")
    return bool(deleted)


def validate_personnel_invitation(*, code):
    """Read-only validation; never grants a session or consumes a credential.

    Acceptance must repeat these checks under locks before changing account state.
    """
    invalid = "This code is invalid, expired or no longer available."
    if not isinstance(code, str) or not 1 <= len(code) <= 128:
        raise ValidationError(invalid)
    digest = hashlib.sha256(code.strip().encode()).hexdigest()
    invitation = PersonnelInvitation.objects.select_related(
        "membership__user", "invited_by",
    ).filter(code_hash=digest, expires_at__gt=timezone.now()).first()
    if invitation is None:
        raise ValidationError(invalid)
    member = invitation.membership
    if not invitation.invited_by.is_active or invitation.email != member.user.email:
        raise ValidationError(invalid)
    try:
        ready = staff_activation_readiness(actor=invitation.invited_by, membership=member)
    except PermissionDenied:
        raise ValidationError(invalid) from None
    if not ready["configuration_ready"]:
        raise ValidationError(invalid)
    return invitation


def _locked_password_setup(*, code, password, confirmation):
    """Validate under locks held by the caller until transaction completion."""
    invitation = validate_personnel_invitation(code=code)
    try:
        actor, member = _locked_membership(invitation.invited_by, invitation.membership)
    except (PermissionDenied, User.DoesNotExist, BusinessEntity.DoesNotExist,
            BusinessEntityStaffMembership.DoesNotExist):
        raise ValidationError("This code is invalid, expired or no longer available.") from None
    locked = PersonnelInvitation.objects.select_for_update().filter(
        pk=invitation.pk, membership=member, code_hash=invitation.code_hash,
        expires_at__gt=timezone.now(),
    ).first()
    if (locked is None or locked.invited_by_id != actor.pk
            or locked.email != member.user.email
            or not staff_activation_readiness(actor=actor, membership=member)["configuration_ready"]):
        raise ValidationError("This code is invalid, expired or no longer available.")
    if not isinstance(password, str) or not password or len(password) > 1024:
        raise ValidationError("Enter a valid password.")
    if password != confirmation:
        raise ValidationError("Passwords do not match.")
    validate_password(password, user=member.user)


    return actor, member, locked


@transaction.atomic
def validate_personnel_password_setup(*, code, password, confirmation):
    """Validate without persisting a password or consuming the invitation."""
    _locked_password_setup(code=code, password=password, confirmation=confirmation)


@transaction.atomic
def accept_personnel_invitation(*, code, password, confirmation):
    """Consume a single-use invitation and activate only restricted login.

    Internal service only; no public endpoint or automatic session creation.
    """
    actor, member, invitation = _locked_password_setup(
        code=code, password=password, confirmation=confirmation,
    )
    user = member.user
    member.restricted_login = True
    member.lifecycle_status = "active"
    member.is_active = True
    member.save(update_fields=["restricted_login", "lifecycle_status", "is_active", "updated_at"])
    from apps.core.notices import personnel_activated
    personnel_activated(member)
    user.set_password(password)
    user.is_active = True
    user.save(update_fields=["password", "is_active"])
    invitation.delete()
    _log(actor, member, "Personnel invitation accepted; restricted login enabled.")
    return user
