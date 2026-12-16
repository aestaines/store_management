"""Business-scoped employee identifier corrections."""
from django.core.exceptions import ValidationError
from django.db import transaction, IntegrityError
from apps.audit_logs.services import Action, record
from .models import BusinessEntityStaffMembership, RetiredEmployeeId
from .staff_access import _authorized_entity


@transaction.atomic
def change_employee_id(*, actor, business_entity, user, employee_id):
    entity = _authorized_entity(actor, business_entity)
    membership = BusinessEntityStaffMembership.objects.select_for_update().filter(
        business_entity=entity, user_id=getattr(user, "pk", user)
    ).first()
    if membership is None:
        raise ValidationError("Personnel membership not found.")
    value = employee_id.strip().upper()
    if not value or len(value) > 50:
        raise ValidationError("Employee ID is required and must not exceed 50 characters.")
    if BusinessEntityStaffMembership.objects.filter(
        business_entity=entity, employee_id__iexact=value
    ).exclude(pk=membership.pk).exists():
        raise ValidationError("Employee ID is already assigned in this business.")
    old = membership.employee_id
    if old == value:
        return membership
    if RetiredEmployeeId.objects.filter(business_entity=entity, employee_id__iexact=value).exists():
        raise ValidationError("Employee ID has been retired in this business.")
    try:
        with transaction.atomic():
            if old:
                RetiredEmployeeId.objects.create(business_entity=entity, membership=membership, employee_id=old.upper())
            membership.employee_id = value
            membership.save(update_fields=["employee_id", "updated_at"])
    except IntegrityError as exc:
        raise ValidationError("Employee ID is already assigned in this business.") from exc
    record(Action.UPDATE, "accounts", user=actor, instance=membership,
           old={"employee_id": old},
           new={"employee_id": value, "business_entity_id": entity.pk},
           message="Business personnel employee ID corrected.")
    return membership
