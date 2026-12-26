"""Audited individual capability configuration.

Configuration records are not effective authorization decisions.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.accounts.business_access import business_administration_role
from apps.accounts.models import BusinessEntityStaffMembership, User
from apps.accounts.personnel_middleware import validated_personnel_membership
from apps.audit_logs.services import Action, record
from apps.core.action_registry import action_for
from apps.core.entitlements import module_status, subscription_snapshot
from apps.core.models import ResourceCapability
from apps.stores.models import BusinessEntity

from .models import PersonnelCapabilityOverride


def editable_capabilities(business_id):
    """Return registered, active and subscribed action capabilities."""

    snapshot = subscription_snapshot(business_id)

    capabilities = ResourceCapability.objects.select_related(
        "resource__module",
        "action",
    ).filter(
        is_active=True,
        resource__is_active=True,
        action__is_active=True,
        resource__module__available=True,
        resource__module__enabled=True,
    )

    editable = set()
    statuses = {}

    for capability in capabilities:
        module_key = capability.resource.module_id

        contract = action_for(
            module_key,
            capability.resource.code,
            capability.action.code,
        )

        if contract is None:
            continue

        if module_key not in statuses:
            statuses[module_key] = module_status(
                business_id=business_id,
                key=module_key,
                snapshot=snapshot,
            ).entitled

        if statuses[module_key]:
            editable.add(capability.pk)

    return editable


@transaction.atomic
def replace_personnel_capability_overrides(
    *,
    actor,
    business_id,
    membership_id,
    overrides,
    expected_overrides,
    expected_editable,
):
    """Replace visible individual exceptions within one business.

    Omitted editable capabilities inherit their position policy.
    Unavailable existing overrides are preserved.
    """

    if not getattr(actor, "is_authenticated", False):
        raise PermissionDenied("Authentication required.")

    actor = User.objects.filter(
        pk=actor.pk,
        is_active=True,
        is_superuser=False,
        is_staff=False,
    ).first()

    if actor is None:
        raise PermissionDenied("Invalid business administrator.")

    business = BusinessEntity.objects.select_for_update().filter(
        pk=business_id,
        is_active=True,
    ).first()

    if (
        business is None
        or business.primary_owner_id != actor.pk
        or business_administration_role(actor, business) != "owner"
    ):
        raise PermissionDenied(
            "Only the primary business owner may configure exceptions."
        )

    member = (
        BusinessEntityStaffMembership.objects
        .select_for_update()
        .filter(
            pk=membership_id,
            business_entity=business,
            is_active=True,
            lifecycle_status="active",
            user__is_active=True,
            user__is_superuser=False,
            user__is_staff=False,
        )
        .first()
    )

    if member is None:
        raise PermissionDenied(
            "Choose active personnel in this business."
        )

    validated = validated_personnel_membership(member.user)

    if validated.pk != member.pk:
        raise PermissionDenied("Invalid personnel scope.")

    if business_administration_role(member.user, business) is not None:
        raise PermissionDenied(
            "Administrative accounts cannot receive personnel exceptions."
        )

    if not isinstance(overrides, dict):
        raise ValidationError("Invalid capability configuration.")

    if not isinstance(expected_overrides, dict):
        raise ValidationError("Invalid previous configuration.")

    requested = dict(overrides)

    if any(
        type(key) is not int or key <= 0
        for key in requested
    ):
        raise ValidationError("Invalid capability identifier.")

    if any(
        decision not in PersonnelCapabilityOverride.Decision.values
        for decision in requested.values()
    ):
        raise ValidationError(
            "Choose allow or deny; omit inherited capabilities."
        )

    editable = editable_capabilities(business.pk)

    if not set(requested) <= editable:
        raise PermissionDenied(
            "A requested capability is unavailable to this business."
        )

    previous = dict(
        member.capability_overrides.values_list(
            "capability_id",
            "decision",
        )
    )

    visible = {
        key: value
        for key, value in previous.items()
        if key in editable
    }

    if (
        set(expected_editable) != editable
        or expected_overrides != visible
    ):
        raise ValidationError(
            "Capability exceptions changed. Reload and review."
        )

    desired = {
        key: value
        for key, value in previous.items()
        if key not in editable
    }

    desired.update(requested)

    if previous == desired:
        return member

    member.capability_overrides.filter(
        capability_id__in=set(previous) - set(desired),
    ).delete()

    for capability_id, decision in sorted(desired.items()):
        if previous.get(capability_id) != decision:
            PersonnelCapabilityOverride.objects.update_or_create(
                membership=member,
                capability_id=capability_id,
                defaults={"decision": decision},
            )

    record(
        Action.PERMISSION_CHANGE,
        "organization",
        user=actor,
        instance=member,
        old={
            "capability_overrides": {
                str(key): value
                for key, value in previous.items()
            },
        },
        new={
            "business_entity_id": business.pk,
            "capability_overrides": {
                str(key): value
                for key, value in desired.items()
            },
        },
        message="Personnel capability exceptions replaced.",
    )

    return member
