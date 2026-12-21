"""Internal assignment primitives; callers must authorize the acting administrator."""
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.core.models import ResourceCapability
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
