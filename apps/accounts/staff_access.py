"""Staff membership foundation. Not an invitation or operational access API."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.audit_logs.services import Action, record
from apps.stores.models import BusinessEntity
from .employee_ids import validate_new_employee_id
from .business_permission_service import has_business_permission
from .business_access import can_manage_business_administrators
from .models import BusinessEntityStaffMembership, User, UserStoreAssignment


def _authorized_entity(actor, business_entity, permission="personnel.manage"):
    entity = BusinessEntity.objects.select_for_update().filter(
        pk=getattr(business_entity, "pk", business_entity), is_active=True,
    ).first()
    if entity is None or not has_business_permission(actor, entity, permission):
        raise PermissionDenied("You are not authorized to administer this business.")
    return entity


@transaction.atomic
def register_staff_membership(*, actor, business_entity, user, role, employee_id):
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
    employee_id = validate_new_employee_id(entity, employee_id)
    membership, created = BusinessEntityStaffMembership.objects.get_or_create(
        business_entity=entity, user=target,
        defaults={"created_by": actor, "role": role, "employee_id": employee_id},
    )
    if not created:
        raise ValidationError("A staff membership already exists.")
    record(Action.CREATE, "accounts", user=actor, instance=membership,
           new={"business_entity_id": entity.pk, "user_id": target.pk, "role": role, "employee_id": employee_id, "is_active": True},
           message="Business staff membership registered.")
    return membership


@transaction.atomic
def change_staff_role(*, actor, business_entity, user, role):
    entity = _authorized_entity(actor, business_entity, "staff_access.manage")
    if role not in dict(BusinessEntityStaffMembership._meta.get_field("role").choices):
        raise ValidationError("Choose a permitted staff role.")
    membership = BusinessEntityStaffMembership.objects.select_for_update().filter(
        business_entity=entity, user_id=getattr(user, "pk", None),
    ).first()
    if membership is None:
        raise ValidationError("No staff membership exists.")
    if membership.lifecycle_status == "inactive":
        raise ValidationError("Inactive staff roles cannot be changed.")
    if membership.lifecycle_status == "active" and not membership.is_active:
        raise ValidationError("Inconsistent staff membership status.")
    if membership.lifecycle_status == "pending":
        target = User.objects.select_for_update().get(pk=membership.user_id)
        if membership.is_active or target.is_active or target.has_usable_password():
            raise ValidationError("Inconsistent pending staff status.")
    old = membership.role
    if old != role:
        if not can_manage_business_administrators(actor, entity):
            raise PermissionDenied("Only the owner or platform may change personnel roles.")
        if membership.permission_overrides.exists():
            raise ValidationError("Reset individual permissions before changing the staff role.")
        membership.role = role
        membership.save(update_fields=["role", "updated_at"])
        record(Action.UPDATE, "accounts", user=actor, instance=membership,
               old={"role": old}, new={"role": role}, message="Business staff role changed.")
    return membership


@transaction.atomic
def deactivate_staff_membership(*, actor, business_entity, user):
    """Revoke membership and its branch assignments atomically."""
    entity = _authorized_entity(actor, business_entity, "staff_access.manage")
    membership = BusinessEntityStaffMembership.objects.select_for_update().filter(
        business_entity=entity, user_id=getattr(user, "pk", None), is_active=True,
    ).first()
    if membership is None:
        raise ValidationError("No active staff membership exists.")
    target = User.objects.select_for_update().get(pk=membership.user_id)
    assignments = list(UserStoreAssignment.objects.select_for_update().filter(
        user=target, store__business_entity=entity, is_active=True,
    ).order_by("pk"))
    old_primary = target.store_id
    # Do not silently switch to another business or leave an invalid primary.
    if any(a.store_id == old_primary for a in assignments):
        if UserStoreAssignment.objects.filter(
            user=target, is_active=True, store__is_active=True,
        ).exclude(store__business_entity=entity).exists():
            raise ValidationError("Resolve the primary branch explicitly before deactivating this membership.")
        target.store_id = None
        target.save(update_fields=["store"])
    for assignment in assignments:
        assignment.is_active = False
        assignment.save(update_fields=["is_active", "updated_at"])
        record(Action.UPDATE, "accounts", user=actor, instance=assignment,
               old={"is_active": True, "primary_store_id": old_primary},
               new={"is_active": False, "primary_store_id": target.store_id, "business_entity_id": entity.pk},
               message="Branch assignment revoked with staff membership.")
    from apps.core.functional_roles import revoke_departing_roles
    revoke_departing_roles(user_id=target.pk, member_id=membership.pk, actor=actor)
    from apps.organization.services import close_personnel_organization_links
    close_personnel_organization_links(actor=actor, membership=membership)
    from .personnel_grant_revocation import revoke_personnel_granular_overrides
    revoke_personnel_granular_overrides(actor=actor, membership=membership)
    membership.is_active = False
    membership.lifecycle_status = "inactive"
    membership.save(update_fields=["is_active", "lifecycle_status", "updated_at"])
    record(Action.UPDATE, "accounts", user=actor, instance=membership,
           old={"is_active": True}, new={"is_active": False},
           message="Business staff membership deactivated.")
    return membership
