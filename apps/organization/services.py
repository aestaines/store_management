"""Organization metadata only; never grants operational permissions."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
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
def assign_position(*, actor, business_entity, membership_id, position_id, unit_id=None):
    entity = _entity(actor, business_entity)
    member = BusinessEntityStaffMembership.objects.select_for_update().filter(
        pk=membership_id, business_entity=entity, lifecycle_status__in=["pending", "active"]).first()
    if member is None:
        raise ValidationError("Choose eligible personnel in this business.")
    assignment = PersonnelPositionAssignment.objects.filter(membership=member).first()
    old = {"position_id": assignment.position_id, "unit_id": assignment.unit_id} if assignment else {}
    if assignment is None:
        assignment = PersonnelPositionAssignment(membership=member)
    assignment.position_id, assignment.unit_id = position_id, unit_id
    assignment.full_clean()
    assignment.save()
    record(Action.UPDATE if old else Action.CREATE, "organization", user=actor, instance=assignment,
           old=old, new={"business_entity_id": entity.pk, "position_id": position_id, "unit_id": unit_id})
    return assignment


@transaction.atomic
def set_supervisor(*, actor, business_entity, membership_id, supervisor_id):
    entity = _entity(actor, business_entity)
    eligible = BusinessEntityStaffMembership.objects.select_for_update().filter(
        business_entity=entity, lifecycle_status__in=["pending", "active"])
    member = eligible.filter(pk=membership_id).first()
    supervisor = eligible.filter(pk=supervisor_id).first()
    if member is None or supervisor is None:
        raise ValidationError("Choose eligible personnel in this business.")
    relationship = ReportingRelationship.objects.filter(membership=member).first()
    old = {"supervisor_id": relationship.supervisor_id} if relationship else {}
    if relationship is None:
        relationship = ReportingRelationship(membership=member)
    relationship.supervisor = supervisor
    relationship.full_clean()
    relationship.save()
    record(Action.UPDATE if old else Action.CREATE, "organization", user=actor, instance=relationship,
           old=old, new={"business_entity_id": entity.pk, "supervisor_id": supervisor.pk})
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
