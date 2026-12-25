"""Owner-controlled administrator capability delegation.

Configuration only. This service does not activate runtime
authorization or grant access to unreviewed actions.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.accounts.business_access import business_administration_role
from apps.accounts.models import BusinessEntityMembership, User
from apps.audit_logs.services import Action, record
from apps.organization.personnel_capability_assignments import (
    editable_capabilities,
)
from apps.organization.page_assignments import lock_owned_business

from .action_security_policy import is_delegable_action
from .models import AdministratorCapabilityGrant, ResourceCapability


def editable_administrator_capabilities(business_id):
    eligible = editable_capabilities(business_id)

    capabilities = ResourceCapability.objects.filter(
        pk__in=eligible,
    ).select_related(
        "resource",
        "action",
    )

    return {
        capability.pk
        for capability in capabilities
        if is_delegable_action(
            f"{capability.resource.module_id}."
            f"{capability.resource.code}."
            f"{capability.action.code}"
        )
    }


def _validated_ids(values):
    if not isinstance(
        values,
        (list, tuple, set, frozenset),
    ):
        raise ValidationError(
            "Expected a collection of capability identifiers."
        )

    if any(
        type(value) is not int or value <= 0
        for value in values
    ):
        raise ValidationError(
            "Invalid capability identifier."
        )

    return set(values)


@transaction.atomic
def replace_administrator_capabilities(
    *,
    actor,
    business_id,
    membership_id,
    capability_ids,
    expected_selected,
    expected_editable,
):
    if not getattr(actor, "is_authenticated", False):
        raise PermissionDenied(
            "Authentication is required."
        )

    current = User.objects.filter(
        pk=actor.pk,
        is_active=True,
        is_superuser=False,
        is_staff=False,
    ).first()

    if current is None:
        raise PermissionDenied(
            "An active business owner is required."
        )

    business = lock_owned_business(
        current,
        business_id,
    )

    if (
        business.primary_owner_id != current.pk
        or business_administration_role(
            current,
            business.pk,
        ) != "owner"
    ):
        raise PermissionDenied(
            "Only the business owner can delegate capabilities."
        )

    member = (
        BusinessEntityMembership.objects
        .select_for_update()
        .filter(
            pk=membership_id,
            business_entity=business,
            role=BusinessEntityMembership.Role.ADMINISTRATOR,
            is_active=True,
            user__is_active=True,
            user__is_superuser=False,
            user__is_staff=False,
        )
        .exclude(
            user_id=business.primary_owner_id,
        )
        .first()
    )

    if member is None:
        raise PermissionDenied(
            "Choose an active administrator in this business."
        )

    requested = _validated_ids(capability_ids)
    reviewed_selected = _validated_ids(expected_selected)
    reviewed_editable = _validated_ids(expected_editable)

    editable = editable_administrator_capabilities(
        business.pk,
    )

    previous = set(
        member.capability_grants.values_list(
            "capability_id",
            flat=True,
        )
    )

    if not requested <= editable:
        raise PermissionDenied(
            "A requested capability is unavailable "
            "or not delegable."
        )

    if (
        reviewed_editable != editable
        or reviewed_selected != previous & editable
    ):
        raise ValidationError(
            "Administrator capabilities changed. "
            "Reload and review before saving."
        )

    # Preserve grants outside the currently editable scope.
    # Their presence does not authorize unavailable actions.
    desired = (previous - editable) | requested

    if desired == previous:
        return member

    member.capability_grants.filter(
        capability_id__in=previous - desired,
    ).delete()

    for capability_id in sorted(desired - previous):
        AdministratorCapabilityGrant.objects.create(
            membership=member,
            capability_id=capability_id,
        )

    record(
        Action.PERMISSION_CHANGE,
        "accounts",
        user=current,
        instance=member,
        old={
            "capability_ids": sorted(previous),
        },
        new={
            "business_entity_id": business.pk,
            "capability_ids": sorted(desired),
        },
        message="Administrator capability access replaced.",
    )

    return member


@transaction.atomic
def revoke_administrator_capabilities(
    *,
    actor,
    business_id,
    membership_id,
    capability_ids,
    expected_selected,
):
    """Permanently revoke stored administrator capability grants.

    Revocation remains available even when a capability,
    module or subscription is temporarily unavailable.

    This operation cannot create or restore any grant.
    """
    if not getattr(actor, "is_authenticated", False):
        raise PermissionDenied(
            "Authentication is required."
        )

    current = User.objects.filter(
        pk=actor.pk,
        is_active=True,
        is_superuser=False,
        is_staff=False,
    ).first()

    if current is None:
        raise PermissionDenied(
            "An active business owner is required."
        )

    business = lock_owned_business(
        current,
        business_id,
    )

    if (
        business.primary_owner_id != current.pk
        or business_administration_role(
            current,
            business.pk,
        ) != "owner"
    ):
        raise PermissionDenied(
            "Only the business owner can revoke capabilities."
        )

    member = (
        BusinessEntityMembership.objects
        .select_for_update()
        .filter(
            pk=membership_id,
            business_entity=business,
            role=BusinessEntityMembership.Role.ADMINISTRATOR,
        )
        .exclude(
            user_id=business.primary_owner_id,
        )
        .first()
    )

    if member is None:
        raise PermissionDenied(
            "Choose an administrator in this business."
        )

    requested = _validated_ids(capability_ids)
    reviewed = _validated_ids(expected_selected)

    previous = set(
        member.capability_grants.values_list(
            "capability_id",
            flat=True,
        )
    )

    if reviewed != previous:
        raise ValidationError(
            "Administrator capabilities changed. "
            "Reload and review before revoking."
        )

    if not requested <= previous:
        raise ValidationError(
            "A requested capability is not currently granted."
        )

    if not requested:
        return member

    desired = previous - requested

    member.capability_grants.filter(
        capability_id__in=requested,
    ).delete()

    record(
        Action.PERMISSION_CHANGE,
        "accounts",
        user=current,
        instance=member,
        old={
            "capability_ids": sorted(previous),
        },
        new={
            "business_entity_id": business.pk,
            "capability_ids": sorted(desired),
            "revoked_capability_ids": sorted(requested),
        },
        message="Administrator capabilities permanently revoked.",
    )

    return member
