"""Provision staff identities without enabling legacy operational access."""
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction

from apps.audit_logs.services import Action, record
from .models import BusinessEntityStaffMembership, RetiredEmployeeId, User
from .staff_access import _authorized_entity


@transaction.atomic
def provision_staff_account(*, actor, business_entity, username, email, role, employee_id,
                            first_name="", last_name=""):
    entity = _authorized_entity(actor, business_entity)
    if role not in dict(BusinessEntityStaffMembership._meta.get_field("role").choices):
        raise ValidationError("Choose a permitted staff role.")
    employee_id = employee_id.strip().upper()
    if not employee_id or len(employee_id) > 50:
        raise ValidationError("Employee ID is required and must not exceed 50 characters.")
    if BusinessEntityStaffMembership.objects.filter(business_entity=entity, employee_id__iexact=employee_id).exists():
        raise ValidationError("Employee ID is already assigned in this business.")
    if RetiredEmployeeId.objects.filter(business_entity=entity, employee_id__iexact=employee_id).exists():
        raise ValidationError("Employee ID has been retired in this business.")
    username = User.normalize_username(username.strip())
    email = email.strip().lower()
    validate_email(email)
    target = User(username=username, email=email, first_name=first_name,
                  last_name=last_name, is_active=False, is_staff=False,
                  is_superuser=False)
    target.set_unusable_password()
    # Never attach or modify an existing identity.
    target.full_clean(validate_unique=False, validate_constraints=False)
    if User.objects.filter(username__iexact=username).exists() or User.objects.filter(email__iexact=email).exists():
        raise ValidationError("An account with these details cannot be provisioned.")
    try:
        with transaction.atomic():
            target.save(force_insert=True)
            membership = BusinessEntityStaffMembership.objects.create(
                business_entity=entity, user=target, created_by=actor, role=role, employee_id=employee_id,
                is_active=False,
            )
    except IntegrityError as exc:
        raise ValidationError("An account with these details cannot be provisioned.") from exc
    record(Action.CREATE, "accounts", user=actor, instance=target,
           new={"user_id": target.pk, "business_entity_id": entity.pk, "is_active": False},
           message="Pending staff identity provisioned.")
    record(Action.CREATE, "accounts", user=actor, instance=membership,
           new={"user_id": target.pk, "business_entity_id": entity.pk, "role": role, "employee_id": employee_id, "is_active": False},
           message="Pending business staff membership provisioned.")
    return membership
