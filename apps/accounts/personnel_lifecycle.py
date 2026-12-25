"""Lifecycle controls for securely onboarded, single-business personnel."""
from django.core.exceptions import ValidationError
from django.db import transaction
from .models import BusinessEntityMembership, BusinessEntityStaffMembership, UserStoreAssignment, PersonnelInvitation, PersonnelTemporaryCredential
from .personnel_invitations import _locked_membership, _log
from .staff_access import deactivate_staff_membership
from .services import terminate_sessions


def _guard(actor, member):
    user = member.user
    if (actor.pk == user.pk or not member.restricted_login or user.is_superuser
            or user.is_staff or user.groups.exists() or user.user_permissions.exists()
            or BusinessEntityMembership.objects.filter(user=user).exists()
            or BusinessEntityStaffMembership.objects.filter(user=user).exclude(pk=member.pk).exists()
            or UserStoreAssignment.objects.filter(user=user, is_active=True).exclude(
                store__business_entity_id=member.business_entity_id).exists()
            or (user.store_id and user.store.business_entity_id != member.business_entity_id)):
        raise ValidationError("This account requires separate platform review.")


@transaction.atomic
def deactivate_personnel(*, actor, membership):
    actor, member = _locked_membership(actor, membership)
    _guard(actor, member)
    if member.lifecycle_status != "active" or not member.is_active:
        raise ValidationError("Only active personnel can be deactivated.")
    deactivate_staff_membership(actor=actor, business_entity=member.business_entity, user=member.user)
    user = member.user
    user.is_active = False
    user.set_unusable_password()
    user.store_id = None
    user.save(update_fields=["is_active", "password", "store"])
    PersonnelInvitation.objects.filter(membership=member).delete()
    PersonnelTemporaryCredential.objects.filter(membership=member).delete()
    terminate_sessions(user)
    _log(actor, member, "Personnel login disabled and sessions revoked.")


@transaction.atomic
def reopen_personnel(*, actor, membership):
    actor, member = _locked_membership(actor, membership)
    _guard(actor, member)
    user = member.user
    if (member.lifecycle_status != "inactive" or member.is_active or user.is_active
            or user.has_usable_password() or user.store_id
            or UserStoreAssignment.objects.filter(user=user, is_active=True).exists()):
        raise ValidationError("Inactive account configuration requires review.")
    PersonnelInvitation.objects.filter(membership=member).delete()
    PersonnelTemporaryCredential.objects.filter(membership=member).delete()
    terminate_sessions(user)
    # Historical individual permissions require owner/platform review.
    if (
        member.permission_overrides.exists()
        or member.page_overrides.exists()
        or member.capability_overrides.exists()
    ):
        from .business_access import can_manage_business_administrators

        if not can_manage_business_administrators(
            actor, member.business_entity
        ):
            raise ValidationError(
                "The owner or platform must review this account before reopening."
            )

    if member.permission_overrides.exists():
        from apps.audit_logs.services import Action, record
        previous = dict(member.permission_overrides.values_list("code", "decision"))
        member.permission_overrides.all().delete()
        record(Action.PERMISSION_CHANGE, "accounts", user=actor, instance=member,
               old={"overrides": previous}, new={"overrides": {}, "business_entity_id": member.business_entity_id},
               message="Individual permissions reset on reopening personnel.")
    from .personnel_grant_revocation import revoke_personnel_granular_overrides
    revoke_personnel_granular_overrides(actor=actor, membership=member)
    member.lifecycle_status = "pending"
    member.save(update_fields=["lifecycle_status", "updated_at"])
    _log(actor, member, "Personnel reopened for secure onboarding.")
