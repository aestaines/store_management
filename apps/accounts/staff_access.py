"""Staff membership foundation. Not an invitation or operational access API."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.audit_logs.services import Action, record
from apps.stores.models import BusinessEntity
from .business_access import can_administer_business_entity
from .models import BusinessEntityStaffMembership, User


def _authorized_entity(actor, business_entity):
    entity = BusinessEntity.objects.select_for_update().filter(
        pk=getattr(business_entity, "pk", business_entity), is_active=True,
    ).first()
    if entity is None or not can_administer_business_entity(actor, entity):
        raise PermissionDenied("You are not authorized to administer this business.")
    return entity


@transaction.atomic
def register_staff_membership(*, actor, business_entity, user, role):
    """Platform-only linking of existing identities pending secure onboarding.

    Business owners must not be able to attach arbitrary existing accounts.
    This foundation does not grant operational permissions or change global roles.
    """
    entity = _authorized_entity(actor, business_entity)
    if not actor.is_superuser:
        raise PermissionDenied("Existing identity linking requires platform authorization.")
    target = User.objects.select_for_update().filter(pk=getattr(user, "pk", None), is_active=True, is_superuser=False).first()
    if target is None:
        raise ValidationError("Choose an active non-platform user.")
    if role not in dict(BusinessEntityStaffMembership._meta.get_field("role").choices):
        raise ValidationError("Choose a permitted staff role.")
    membership, created = BusinessEntityStaffMembership.objects.get_or_create(
        business_entity=entity, user=target,
        defaults={"created_by": actor, "role": role},
    )
    if not created:
        raise ValidationError("A staff membership already exists.")
    record(Action.CREATE, "accounts", user=actor, instance=membership,
           new={"business_entity_id": entity.pk, "user_id": target.pk, "role": role, "is_active": True},
           message="Business staff membership registered.")
    return membership


@transaction.atomic
def change_staff_role(*, actor, business_entity, user, role):
    entity = _authorized_entity(actor, business_entity)
    if role not in dict(BusinessEntityStaffMembership._meta.get_field("role").choices):
        raise ValidationError("Choose a permitted staff role.")
    membership = BusinessEntityStaffMembership.objects.select_for_update().filter(
        business_entity=entity, user_id=getattr(user, "pk", None), is_active=True,
    ).first()
    if membership is None:
        raise ValidationError("No active staff membership exists.")
    old = membership.role
    if old != role:
        membership.role = role
        membership.save(update_fields=["role", "updated_at"])
        record(Action.UPDATE, "accounts", user=actor, instance=membership,
               old={"role": old}, new={"role": role}, message="Business staff role changed.")
    return membership


@transaction.atomic
def deactivate_staff_membership(*, actor, business_entity, user):
    """Deactivate the association only; operational enforcement is a later phase."""
    entity = _authorized_entity(actor, business_entity)
    membership = BusinessEntityStaffMembership.objects.select_for_update().filter(
        business_entity=entity, user_id=getattr(user, "pk", None), is_active=True,
    ).first()
    if membership is None:
        raise ValidationError("No active staff membership exists.")
    membership.is_active = False
    membership.save(update_fields=["is_active", "updated_at"])
    record(Action.UPDATE, "accounts", user=actor, instance=membership,
           old={"is_active": True}, new={"is_active": False},
           message="Business staff membership deactivated.")
    return membership
