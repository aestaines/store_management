"""Internal assisted setup foundation. No public endpoint or login grant."""
import secrets
from datetime import timedelta

from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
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
