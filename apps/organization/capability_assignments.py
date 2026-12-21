"""Internal assignment primitives; callers must authorize the acting administrator."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.accounts.business_access import business_administration_role
from apps.audit_logs.services import Action, record
from apps.core.entitlements import module_status, subscription_snapshot
from apps.core.models import ResourceCapability
from apps.stores.models import BusinessEntity
from .models import JobPosition, JobPositionCapability


@transaction.atomic
def set_position_capability(*, business_id, position_id, capability_id, is_active):
    """Set an explicit grant within a trusted business scope.

    This is not a public authorization boundary or an effective permission check.
    """
    if business_id is None or not isinstance(is_active, bool):
        raise ValidationError("A business scope and boolean status are required.")
    position = JobPosition.objects.select_for_update().filter(
        pk=position_id, business_entity_id=business_id,
    ).first()
    if position is None:
        raise ValidationError("Position is not available in this business.")
    capability = ResourceCapability.objects.filter(pk=capability_id).first()
    if capability is None:
        raise ValidationError("Unknown resource capability.")
    grant = JobPositionCapability.objects.filter(
        position=position, capability=capability,
    ).first()
    if grant is None:
        if not is_active:
            return None
        grant = JobPositionCapability(position=position, capability=capability)
    grant.is_active = is_active
    grant.save()
    return grant


@transaction.atomic
def replace_position_capabilities(*, actor, business_id, position_id, capability_ids):
    """Replace explicit grants, not effective permissions, within one tenant."""
    business = BusinessEntity.objects.select_for_update().filter(pk=business_id, is_active=True).first()
    if business is None or business_administration_role(actor, business) not in ("owner", "administrator"):
        raise PermissionDenied("Only authorized tenant administrators may manage position capabilities.")
    position = JobPosition.objects.select_for_update().filter(
        pk=position_id, business_entity=business, is_active=True,
    ).first()
    if position is None:
        raise ValidationError("Choose an active position in this business.")
    requested = set(capability_ids)
    capabilities = list(ResourceCapability.objects.select_related("resource__module", "action").filter(pk__in=requested))
    if {cap.pk for cap in capabilities} != requested:
        raise ValidationError("Unknown resource capability.")
    snapshot = subscription_snapshot(business.pk)
    for cap in capabilities:
        if not (cap.is_active and cap.resource.is_active and cap.action.is_active):
            raise ValidationError("Choose active resource capabilities.")
        if not module_status(business_id=business.pk, key=cap.resource.module.key, snapshot=snapshot).entitled:
            raise PermissionDenied("Capability is outside the business subscription.")
    previous = set(position.capability_grants.filter(is_active=True).values_list("capability_id", flat=True))
    for capability_id in sorted(previous - requested):
        set_position_capability(business_id=business.pk, position_id=position.pk, capability_id=capability_id, is_active=False)
    for capability_id in sorted(requested - previous):
        set_position_capability(business_id=business.pk, position_id=position.pk, capability_id=capability_id, is_active=True)
    if previous != requested:
        record(Action.PERMISSION_CHANGE, "organization", user=actor, instance=position,
               old={"capability_ids": sorted(previous)},
               new={"business_entity_id": business.pk, "capability_ids": sorted(requested)},
               message="Job position capability assignments replaced.")
    return position
