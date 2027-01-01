"""Organization management and scoped position assignments."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Case, When, Value, IntegerField
from django.utils import timezone
from apps.accounts.business_permission_service import has_business_permission
from apps.accounts.models import BusinessEntityStaffMembership
from apps.stores.models import BusinessEntity
from apps.audit_logs.services import Action, record
from .models import OrganizationUnit, JobPosition, PersonnelPositionAssignment, ReportingRelationship, OrganizationUnitType


def _entity(actor, business_entity):
    entity = BusinessEntity.objects.select_for_update().filter(
        pk=getattr(business_entity, "pk", business_entity), is_active=True).first()
    if entity is None or not has_business_permission(actor, entity, "personnel.manage"):
        raise PermissionDenied
    return entity


@transaction.atomic
def save_unit(*, actor, business_entity, code, name, unit_type_id, parent_id=None, unit_id=None):
    entity = _entity(actor, business_entity)
    unit = OrganizationUnit(business_entity=entity)
    if unit_id is not None:
        unit = OrganizationUnit.objects.filter(pk=unit_id, business_entity=entity).first()
        if unit is None:
            raise ValidationError("Choose a unit in this business.")
    old = {"code": unit.code, "name": unit.name, "parent_id": unit.parent_id, "unit_type_id": unit.unit_type_id} if unit.pk else {}
    unit.code, unit.name, unit.unit_type_id, unit.parent_id = code, name, unit_type_id, parent_id
    unit.full_clean()
    unit.save()
    record(Action.UPDATE if old else Action.CREATE, "organization", user=actor, instance=unit,
           old=old, new={"business_entity_id": entity.pk, "code": code, "name": name, "unit_type_id": unit_type_id, "parent_id": parent_id})
    return unit


@transaction.atomic
def create_position(*, actor, business_entity, code, title):
    entity = _entity(actor, business_entity)
    position = JobPosition(business_entity=entity, code=code, title=title)
    position.full_clean()
    position.save()
    record(Action.CREATE, "organization", user=actor, instance=position,
           new={"business_entity_id": entity.pk, "code": code, "title": title})
    return position


@transaction.atomic
def assign_position(*, actor, business_entity, membership_id, position_id, unit_id=None, is_primary=True):
    entity = _entity(actor, business_entity)
    member = BusinessEntityStaffMembership.objects.select_for_update().filter(
        pk=membership_id, business_entity=entity, lifecycle_status__in=["pending", "active"]).first()
    if member is None:
        raise ValidationError("Choose eligible personnel in this business.")
    position = JobPosition.objects.filter(pk=position_id, business_entity=entity, is_active=True).first()
    unit = OrganizationUnit.objects.filter(pk=unit_id, business_entity=entity, is_active=True).first() if unit_id is not None else None
    if position is None or (unit_id is not None and unit is None):
        raise ValidationError("Choose an active position and unit in this business.")
    from apps.accounts.business_access import business_administration_role
    if business_administration_role(actor, entity) != "owner":
        if (
            position.page_grants.filter(is_allowed=True).exists()
            or position.capability_grants.filter(is_active=True).exists()
        ):
            raise PermissionDenied(
                "Only the business owner may assign positions "
                "with granular permissions."
            )
    if position.access_policy:
        from apps.accounts.staff_permissions import editable_override_codes
        from apps.accounts.operational_access import position_codes
        if not position_codes(position, entity) <= editable_override_codes(actor, entity):
            raise PermissionDenied
    current = PersonnelPositionAssignment.objects.filter(membership=member, ended_at__isnull=True)
    if not is_primary:
        raise ValidationError("Additional responsibilities must be assigned as roles, not positions.")
    if current.exists():
        raise ValidationError("End the current official position before assigning another.")
    assignment = PersonnelPositionAssignment(membership=member, position=position, unit=unit, is_primary=is_primary)
    assignment.full_clean(exclude=['current_member_key'])
    assignment.save()
    record(Action.CREATE, "organization", user=actor, instance=assignment,
           new={"business_entity_id": entity.pk, "position_id": position.pk, "unit_id": unit.pk if unit else None, "is_primary": is_primary})
    return assignment


@transaction.atomic
def set_supervisor(*, actor, business_entity, membership_id, supervisor_id, is_primary=True):
    entity = _entity(actor, business_entity)
    eligible = BusinessEntityStaffMembership.objects.select_for_update().filter(
        business_entity=entity, lifecycle_status__in=["pending", "active"])
    member = eligible.filter(pk=membership_id).first()
    supervisor = eligible.filter(pk=supervisor_id).first()
    if member is None or supervisor is None:
        raise ValidationError("Choose eligible personnel in this business.")
    current = ReportingRelationship.objects.filter(membership=member, ended_at__isnull=True)
    if current.filter(supervisor=supervisor).exists():
        raise ValidationError("This reporting relationship already exists.")
    if is_primary and current.filter(is_primary=True).exists():
        raise ValidationError("End the current primary reporting relationship first.")
    relationship = ReportingRelationship(membership=member, supervisor=supervisor, is_primary=is_primary)
    relationship.full_clean(exclude=['current_supervisor_key', 'primary_member_key'])
    relationship.save()
    record(Action.CREATE, "organization", user=actor, instance=relationship,
           new={"business_entity_id": entity.pk, "supervisor_id": supervisor.pk, "is_primary": is_primary})
    return relationship


@transaction.atomic
def create_unit_type(*, actor, business_entity, name):
    entity = _entity(actor, business_entity)
    kind = OrganizationUnitType(business_entity=entity, name=name.strip())
    kind.full_clean()
    kind.save()
    record(Action.CREATE, "organization", user=actor, instance=kind,
           new={"business_entity_id": entity.pk, "name": kind.name})
    return kind


@transaction.atomic
def end_assignment(*, actor, business_entity, assignment_id, kind):
    entity = _entity(actor, business_entity)
    model = {"position": PersonnelPositionAssignment, "reporting": ReportingRelationship}.get(kind)
    if model is None:
        raise ValidationError("Unknown assignment kind.")
    assignment = model.objects.select_for_update().filter(
        pk=assignment_id, membership__business_entity=entity, ended_at__isnull=True).first()
    if assignment is None:
        raise ValidationError("Choose a current assignment in this business.")
    assignment.ended_at = timezone.now()
    assignment.save(update_fields=["ended_at", "updated_at"])
    record(Action.UPDATE, "organization", user=actor, instance=assignment,
           old={"ended_at": None}, new={"ended_at": assignment.ended_at.isoformat(), "business_entity_id": entity.pk})
    return assignment


@transaction.atomic
def designate_primary(*, actor, business_entity, assignment_id, kind):
    """Switch primary supervisor without ending either reporting relationship."""
    entity = _entity(actor, business_entity)
    if kind != "reporting":
        raise ValidationError("Official positions must be changed through a formal appointment.")
    model = ReportingRelationship
    target = model.objects.select_for_update().filter(
        pk=assignment_id, membership__business_entity=entity,
        membership__lifecycle_status__in=["pending", "active"], ended_at__isnull=True).first()
    if target is None:
        raise ValidationError("Choose a current assignment for eligible personnel.")
    target.full_clean(exclude=['current_supervisor_key', 'primary_member_key'])
    previous = model.objects.select_for_update().filter(
        membership_id=target.membership_id, ended_at__isnull=True, is_primary=True).exclude(pk=target.pk)
    for assignment in previous:
        assignment.is_primary = False
        assignment.save(update_fields=["is_primary", "updated_at"])
        record(Action.UPDATE, "organization", user=actor, instance=assignment,
               old={"is_primary": True}, new={"is_primary": False, "business_entity_id": entity.pk})
    if not target.is_primary:
        target.is_primary = True
        target.save(update_fields=["is_primary", "updated_at"])
        record(Action.UPDATE, "organization", user=actor, instance=target,
               old={"is_primary": False}, new={"is_primary": True, "business_entity_id": entity.pk})
    return target


@transaction.atomic
def replace_position(*, actor, business_entity, membership_id, expected_assignment_id, position_id, unit_id=None):
    """Formal promotion or transfer; preserve the previous appointment."""
    entity = _entity(actor, business_entity)
    member = BusinessEntityStaffMembership.objects.select_for_update().filter(
        pk=membership_id, business_entity=entity, lifecycle_status__in=["pending", "active"]).first()
    if member is None:
        raise ValidationError("Choose eligible personnel in this business.")
    current = list(PersonnelPositionAssignment.objects.select_for_update().filter(
        membership=member, ended_at__isnull=True)[:2])
    if len(current) != 1 or current[0].pk != expected_assignment_id:
        raise ValidationError("Current position has changed or requires reconciliation. Refresh and try again.")
    previous = current[0]
    if previous.position_id == position_id and previous.unit_id == unit_id:
        raise ValidationError("Choose a different position or organizational unit.")
    end_assignment(actor=actor, business_entity=entity, assignment_id=previous.pk, kind="position")
    return assign_position(actor=actor, business_entity=entity, membership_id=member.pk,
                           position_id=position_id, unit_id=unit_id)


def assignment_history(*, actor, business_entity, membership_id, kind):
    """Authorized history, current first and newest appointment first within each group."""
    if not has_business_permission(actor, business_entity, "personnel.manage"):
        raise PermissionDenied
    model = {"position": PersonnelPositionAssignment, "reporting": ReportingRelationship}.get(kind)
    if model is None:
        raise ValidationError("Unknown assignment kind.")
    return model.objects.filter(
        membership_id=membership_id, membership__business_entity=business_entity,
        membership__business_entity__is_active=True
    ).annotate(
        history_order=Case(When(ended_at__isnull=True, then=Value(0)),
                           default=Value(1), output_field=IntegerField())
    ).order_by("history_order", "-created_at", "-pk")


@transaction.atomic
def set_organization_status(*, actor, business_entity, kind, object_id, is_active):
    """Retire or restore organization metadata without deleting history."""
    entity = _entity(actor, business_entity)
    model = {"unit": OrganizationUnit, "position": JobPosition, "unit_type": OrganizationUnitType}.get(kind)
    if model is None or not isinstance(is_active, bool):
        raise ValidationError("Invalid organization status request.")
    target = model.objects.select_for_update().filter(pk=object_id, business_entity=entity).first()
    if target is None:
        raise ValidationError("Choose a record in this business.")
    if target.is_active == is_active:
        return target
    if not is_active:
        from apps.core.lifecycle import reason
        blocker = reason(target)
        if blocker:
            raise ValidationError(blocker)
    else:
        if kind == "unit":
            if not OrganizationUnitType.objects.filter(pk=target.unit_type_id, business_entity=entity, is_active=True).exists():
                raise ValidationError("Reactivate the unit type first.")
            if target.parent_id and not OrganizationUnit.objects.filter(pk=target.parent_id, business_entity=entity, is_active=True).exists():
                raise ValidationError("Reactivate the parent unit first.")
    old = target.is_active
    target.is_active = is_active
    if is_active:
        target.full_clean()
    target.save(update_fields=["is_active", "updated_at"])
    record(Action.UPDATE, "organization", user=actor, instance=target,
           old={"is_active": old}, new={"is_active": is_active, "business_entity_id": entity.pk})
    return target


def close_personnel_organization_links(*, actor, membership):
    """Internal lifecycle hook; caller must hold the authorized business lock."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("Personnel lifecycle requires an atomic transaction.")
    now = timezone.now()
    entity_id = membership.business_entity_id
    positions = PersonnelPositionAssignment.objects.select_for_update().filter(
        membership=membership, ended_at__isnull=True)
    from django.db.models import Q
    reporting = ReportingRelationship.objects.select_for_update().filter(
        membership__business_entity_id=entity_id, ended_at__isnull=True
    ).filter(Q(membership=membership) | Q(supervisor=membership))
    for records in (positions, reporting):
        for link in records:
            link.ended_at = now
            link.save(update_fields=["ended_at", "updated_at"])
            record(Action.UPDATE, "organization", user=actor, instance=link,
                   old={"ended_at": None}, new={"ended_at": now.isoformat(), "business_entity_id": entity_id},
                   message="Assignment ended by personnel deactivation.")


@transaction.atomic
def edit_metadata(*, actor, business_entity, kind, object_id, name, code=None):
    entity = _entity(actor, business_entity)
    model = {"types": OrganizationUnitType, "positions": JobPosition}.get(kind)
    if model is None:
        raise ValidationError("Unknown metadata kind.")
    target = model.objects.select_for_update().filter(pk=object_id, business_entity=entity).first()
    if target is None:
        raise ValidationError("Choose a record in this business.")
    field = "name" if kind == "types" else "title"
    old = {field: getattr(target, field)}
    setattr(target, field, name.strip())
    if kind == "positions":
        old["code"] = target.code
        target.code = code
    target.full_clean()
    target.save()
    new = {key: getattr(target, key) for key in old}
    record(Action.UPDATE, "organization", user=actor, instance=target, old=old, new=new)
    return target



@transaction.atomic
def bulk_assign_position(*, actor, business_entity, position_id, unit_id=None, expected_assignments, confirm_replacements=False):
    """Apply a reviewed batch atomically; expected_assignments maps member IDs to current appointment IDs or None."""
    entity = _entity(actor, business_entity)
    if not isinstance(expected_assignments, dict) or not 1 <= len(expected_assignments) <= 100:
        raise ValidationError("Select between 1 and 100 personnel.")
    if not JobPosition.objects.filter(pk=position_id, business_entity=entity, is_active=True).exists():
        raise ValidationError("Choose an active position in this business.")
    if unit_id is not None and not OrganizationUnit.objects.filter(pk=unit_id, business_entity=entity, is_active=True).exists():
        raise ValidationError("Choose an active unit in this business.")
    members = list(BusinessEntityStaffMembership.objects.select_for_update().filter(
        pk__in=expected_assignments, business_entity=entity, lifecycle_status__in=["pending", "active"]
    ).order_by("pk"))
    if len(members) != len(expected_assignments):
        raise ValidationError("One or more selected personnel are not eligible in this business.")
    current = {}
    for appointment in PersonnelPositionAssignment.objects.select_for_update().filter(
        membership__in=members, ended_at__isnull=True
    ).order_by("pk"):
        if appointment.membership_id in current:
            raise ValidationError("Current appointments require reconciliation.")
        current[appointment.membership_id] = appointment
    for member in members:
        previous = current.get(member.pk)
        if expected_assignments[member.pk] != (previous.pk if previous else None):
            raise ValidationError("Current appointments changed. Review the batch again.")
        if previous and (previous.position_id != position_id or previous.unit_id != unit_id) and not confirm_replacements:
            raise ValidationError("Confirm transfers and replacements before saving.")
    counts = {"assigned": 0, "replaced": 0, "unchanged": 0}
    for member in members:
        previous = current.get(member.pk)
        args = dict(actor=actor, business_entity=entity, membership_id=member.pk,
                    position_id=position_id, unit_id=unit_id)
        if previous is None:
            assign_position(**args)
            counts["assigned"] += 1
        elif previous.position_id == position_id and previous.unit_id == unit_id:
            counts["unchanged"] += 1
        else:
            replace_position(**args, expected_assignment_id=previous.pk)
            counts["replaced"] += 1
    return counts
