"""Issue and cancel personnel invitations without enabling login."""
from datetime import timedelta
import hashlib
import secrets
from smtplib import SMTPException

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.stores.models import BusinessEntity
from .models import BusinessEntityStaffMembership, PersonnelInvitation, User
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
def issue_personnel_invitation(*, actor, membership, resend=False):
    """Send a private code; acceptance is intentionally not implemented yet."""
    actor, member = _locked_membership(actor, membership)
    if not staff_activation_readiness(actor=actor, membership=member)["configuration_ready"]:
        raise ValidationError("Personnel configuration is not ready.")
    existing = PersonnelInvitation.objects.filter(membership=member).first()
    now = timezone.now()
    if existing and existing.expires_at > now and not resend:
        raise ValidationError("An invitation is already pending.")
    if existing and existing.created_at > now - timedelta(minutes=1):
        raise ValidationError("Wait one minute before sending another invitation.")
    code = secrets.token_urlsafe(32)
    if existing:
        existing.delete()
    invitation = PersonnelInvitation.objects.create(
        membership=member, invited_by=actor, email=member.user.email,
        code_hash=hashlib.sha256(code.encode()).hexdigest(),
        expires_at=now + timedelta(hours=24),
    )
    # Do not expose this service in a view until acceptance is implemented.
    if not send_mail("Personnel invitation",
                     f"Your private personnel invitation code is: {code}\n"
                     "It expires in 24 hours. Do not share it.",
                     None, [invitation.email]):
        raise SMTPException("Invitation email delivery failed.")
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
