"""Internal assisted setup foundation. No public endpoint or login grant."""
import secrets
from datetime import timedelta

from django.contrib.auth.hashers import make_password, check_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import PersonnelInvitation, PersonnelTemporaryCredential
from .personnel_invitations import _locked_membership, _log
from .staff_readiness import staff_activation_readiness


@transaction.atomic
def issue_temporary_credential(*, actor, membership):
    actor, member = _locked_membership(actor, membership)
    if not staff_activation_readiness(actor=actor, membership=member)["configuration_ready"]:
        raise ValidationError("Personnel configuration is not ready.")
    if PersonnelTemporaryCredential.objects.filter(membership=member).exists():
        raise ValidationError("An assisted credential already exists.")
    secret = secrets.token_urlsafe(32)
    PersonnelTemporaryCredential.objects.create(
        membership=member, issued_by=actor, password_hash=make_password(secret),
        expires_at=timezone.now() + timedelta(hours=24),
    )
    PersonnelInvitation.objects.filter(membership=member).delete()
    _log(actor, member, "Temporary personnel credential issued; login remains disabled.")
    return secret


@transaction.atomic
def complete_assisted_setup(*, membership, secret, password, confirmation):
    """Consume a temporary credential and set the permanent password atomically."""
    invalid = "This temporary credential is invalid or expired."
    if not isinstance(secret, str) or not 1 <= len(secret) <= 128:
        raise ValidationError(invalid)
    initial = PersonnelTemporaryCredential.objects.filter(membership=membership).first()
    if initial is None:
        raise ValidationError(invalid)
    try:
        actor, member = _locked_membership(initial.issued_by, membership)
    except PermissionDenied:
        raise ValidationError(invalid) from None
    credential = PersonnelTemporaryCredential.objects.select_for_update().filter(
        pk=initial.pk, membership=member, issued_by=actor, expires_at__gt=timezone.now(),
    ).first()
    if (credential is None or not check_password(secret, credential.password_hash)
            or not staff_activation_readiness(actor=actor, membership=member)["configuration_ready"]):
        raise ValidationError(invalid)
    if not isinstance(password, str) or not 1 <= len(password) <= 1024:
        raise ValidationError("Enter a valid password.")
    if password != confirmation:
        raise ValidationError("Passwords do not match.")
    if check_password(password, credential.password_hash):
        raise ValidationError("Choose a different permanent password.")
    user = member.user
    validate_password(password, user=user)
    user.set_password(password)
    user.is_active = True
    user.save(update_fields=["password", "is_active"])
    member.restricted_login = True
    member.lifecycle_status = "active"
    member.is_active = True
    member.save(update_fields=["restricted_login", "lifecycle_status", "is_active", "updated_at"])
    from apps.core.notices import personnel_activated
    personnel_activated(member)
    credential.delete()
    PersonnelInvitation.objects.filter(membership=member).delete()
    _log(actor, member, "Assisted password setup completed; restricted login enabled.")
    return user


@transaction.atomic
def cancel_temporary_credential(*, actor, membership):
    actor, member = _locked_membership(actor, membership)
    deleted, _ = PersonnelTemporaryCredential.objects.filter(membership=member).delete()
    if deleted:
        _log(actor, member, "Temporary personnel credential cancelled.")
    return bool(deleted)
