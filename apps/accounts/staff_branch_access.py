"""Tenant-aware staff branch management; legacy operational selectors unchanged."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.audit_logs.services import Action, record
from apps.stores.models import Store
from .models import BusinessEntityStaffMembership, User, UserStoreAssignment
from .staff_access import _authorized_entity
from .store_access import assign_user_to_store, set_primary_store


def _context(actor, business_entity, user, store, *, require_active=True):
    entity = _authorized_entity(actor, business_entity, "staff_access.manage")
    branch = Store.objects.select_for_update().filter(
        pk=getattr(store, "pk", store), business_entity=entity,
    ).first()
    if branch is None:
        raise PermissionDenied("Branch is outside the authorized business.")
    target = User.objects.select_for_update().filter(pk=getattr(user, "pk", None)).first()
    if target is None or target.is_superuser:
        raise ValidationError("Choose a non-platform staff user.")
    membership = BusinessEntityStaffMembership.objects.select_for_update().filter(
        business_entity=entity, user=target,
    )
    if require_active:
        from django.db.models import Q
        eligible = Q(is_active=True, lifecycle_status="active") if target.is_active else Q(is_active=False, lifecycle_status="pending")
        if not target.is_active and target.has_usable_password():
            raise ValidationError("Pending staff must not have usable credentials.")
        membership = membership.filter(eligible)
        if not branch.is_active:
            raise ValidationError("Branch must be active.")
    if not membership.exists():
        raise PermissionDenied("Staff membership is required.")
    if require_active or target.store_id == branch.pk:
        # Removing the primary branch can promote another assignment automatically.
        from .branch_permissions import appointment_for
        from .operational_access import position_codes
        from .staff_permissions import editable_override_codes
        appointment = appointment_for(membership.get())
        if appointment and not position_codes(appointment.position, entity) <= editable_override_codes(actor, entity):
            raise PermissionDenied("Changing branches would exceed your delegated permissions.")
    return entity, target, branch


def _guard_primary(actor, entity, target):
    if target.store_id and not actor.is_superuser:
        if not Store.objects.filter(pk=target.store_id, business_entity=entity).exists():
            raise PermissionDenied("Platform authorization is required to change a primary branch outside this business.")


@transaction.atomic
def assign_staff_branch(*, actor, business_entity, user, store, make_primary=False):
    entity, target, branch = _context(actor, business_entity, user, store)
    old_primary = target.store_id
    valid_primary = UserStoreAssignment.objects.filter(
        user=target, store_id=old_primary, is_active=True, store__is_active=True,
    ).exists()
    if make_primary or not valid_primary:
        _guard_primary(actor, entity, target)
    old_active = UserStoreAssignment.objects.filter(user=target, store=branch, is_active=True).exists()
    assignment = assign_user_to_store(target, branch, make_primary=make_primary)
    record(Action.UPDATE, "accounts", user=actor, instance=assignment,
           old={"is_active": old_active, "primary_store_id": old_primary},
           new={"is_active": True, "primary_store_id": target.store_id, "business_entity_id": entity.pk},
           message="Business staff branch assigned.")
    user.store_id = target.store_id
    return assignment


@transaction.atomic
def set_staff_primary_branch(*, actor, business_entity, user, store):
    entity, target, branch = _context(actor, business_entity, user, store)
    _guard_primary(actor, entity, target)
    old_primary = target.store_id
    result = set_primary_store(target, branch)
    record(Action.UPDATE, "accounts", user=actor, instance=target,
           old={"primary_store_id": old_primary},
           new={"primary_store_id": target.store_id, "business_entity_id": entity.pk},
           message="Business staff primary branch changed.")
    user.store_id = target.store_id
    return result


@transaction.atomic
def deactivate_staff_branch(*, actor, business_entity, user, store):
    entity, target, branch = _context(actor, business_entity, user, store, require_active=False)
    assignment = UserStoreAssignment.objects.select_for_update().filter(user=target, store=branch, is_active=True).first()
    if assignment is None:
        raise ValidationError("No active branch assignment exists.")
    old_primary = target.store_id
    if old_primary == branch.pk:
        replacement = UserStoreAssignment.objects.filter(
            user=target, is_active=True, store__is_active=True,
            store__business_entity=entity,
        ).exclude(pk=assignment.pk).order_by("store__name", "store_id").first()
        if replacement is None and UserStoreAssignment.objects.filter(
            user=target, is_active=True, store__is_active=True,
        ).exclude(pk=assignment.pk).exists():
            raise ValidationError("Resolve the primary branch explicitly before removing this assignment.")
        target.store_id = replacement.store_id if replacement else None
        target.save(update_fields=["store"])
    from apps.core.functional_roles import revoke_departing_roles
    revoke_departing_roles(user_id=target.pk, branch_id=branch.pk, actor=actor)
    assignment.is_active = False
    assignment.save(update_fields=["is_active", "updated_at"])
    record(Action.UPDATE, "accounts", user=actor, instance=assignment,
           old={"is_active": True, "primary_store_id": old_primary},
           new={"is_active": False, "primary_store_id": target.store_id, "business_entity_id": entity.pk},
           message="Business staff branch deactivated.")
    user.store_id = target.store_id
    return assignment
