"""Tenant-specific delegated permission checks and audited grant replacement."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.audit_logs.services import Action, record
from apps.stores.models import BusinessEntity
from .business_access import business_administration_role, can_manage_business_administrators
from .business_permissions import is_delegable_business_permission
from .models import BusinessEntityMembership, BusinessPermissionGrant


def has_business_permission(user, business_entity, code):
    if not is_delegable_business_permission(code):
        return False
    role = business_administration_role(user, business_entity)
    if role in ("platform", "owner"):
        return True
    if role != "administrator":
        return False
    return BusinessPermissionGrant.objects.filter(
        membership__business_entity_id=getattr(business_entity, "pk", business_entity),
        membership__business_entity__is_active=True,
        membership__user=user, membership__user__is_active=True,
        membership__is_active=True,
        membership__role=BusinessEntityMembership.Role.ADMINISTRATOR,
        code=code,
    ).exists()


@transaction.atomic
def replace_business_permissions(*, actor, business_entity, membership_id, codes):
    entity = BusinessEntity.objects.select_for_update().filter(
        pk=getattr(business_entity, "pk", business_entity), is_active=True,
    ).first()
    if entity is None or not can_manage_business_administrators(actor, entity):
        raise PermissionDenied("Only the primary owner or platform may manage delegated permissions.")
    membership = BusinessEntityMembership.objects.select_for_update().filter(
        pk=membership_id, business_entity=entity, is_active=True,
        role=BusinessEntityMembership.Role.ADMINISTRATOR, user__is_active=True,
    ).first()
    if membership is None or membership.user_id == entity.primary_owner_id:
        raise ValidationError("Choose an active delegated administrator in this business.")
    if not isinstance(codes, (list, tuple, set, frozenset)) or not all(
        is_delegable_business_permission(code) for code in codes
    ):
        raise ValidationError("Unknown or non-delegable permission.")
    desired = set(codes)
    previous = set(membership.permission_grants.values_list("code", flat=True))
    if desired != previous:
        membership.permission_grants.exclude(code__in=desired).delete()
        BusinessPermissionGrant.objects.bulk_create([
            BusinessPermissionGrant(membership=membership, code=code)
            for code in sorted(desired - previous)
        ])
        record(Action.PERMISSION_CHANGE, "accounts", user=actor, instance=membership,
               old={"permissions": sorted(previous)},
               new={"permissions": sorted(desired), "business_entity_id": entity.pk},
               message="Delegated business permissions replaced.")
    return sorted(desired)
