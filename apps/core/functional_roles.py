"""Owner-managed proposals. Never use these previews to authorize a request."""
from types import MappingProxyType

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F

from apps.accounts.models import (
    BusinessEntityMembership, BusinessEntityStaffMembership, UserStoreAssignment,
)
from apps.audit_logs.services import Action, record
from apps.stores.models import BusinessEntity
from .entitlements import deployment_catalog, module_status
from .models import BranchRoleAssignment, BusinessRole


TEMPLATES = MappingProxyType({
    "cashier": ("aes.retail.pos.open", "aes.retail.pos.hold", "aes.retail.pos.resume"),
    "stock_viewer": ("aes.retail.catalog.view", "aes.retail.inventory.view"),
    "sales_viewer": ("aes.retail.sales.view",),
})
# Expand only after reviewing the scope of each new action.
REVIEWED = frozenset(action for values in TEMPLATES.values() for action in values)


def _owner(actor, business_id):
    if not getattr(actor, "is_authenticated", False) or not actor.is_active:
        raise PermissionDenied
    business = BusinessEntity.objects.select_for_update().filter(
        pk=business_id, primary_owner_id=actor.pk, is_active=True,
    ).first()
    if not business or not BusinessEntityMembership.objects.select_for_update().filter(
        business_entity=business, user_id=actor.pk, user__is_active=True,
        user__is_superuser=False, role=BusinessEntityMembership.Role.OWNER, is_active=True,
    ).exists():
        raise PermissionDenied
    return business


def _eligible(business_id, actions, denied=()):
    if not isinstance(actions, (list, tuple)) or not all(isinstance(x, str) for x in actions):
        return set()
    catalog = deployment_catalog()
    eligible = set()
    for key in REVIEWED.intersection(actions):
        module, _, action = key.rpartition(".")
        definition = catalog.get(module)
        if not definition or action not in definition["actions"]:
            continue
        legacy = definition["actions"][action]
        delegated = definition["delegates"].get(action)
        if {key, legacy, (legacy or "").removeprefix("accounts."), delegated}.intersection(denied):
            continue
        if module_status(business_id=business_id, key=module).entitled:
            eligible.add(key)
    return eligible


@transaction.atomic
def save_role(*, actor, business_id, name, actions, role_id=None):
    business = _owner(actor, business_id)
    name = name.strip() if isinstance(name, str) else ""
    if not name or len(name) > 100:
        raise ValidationError("Provide a role name of up to 100 characters.")
    allowed = _eligible(business.pk, actions)
    if not allowed or len(allowed) != len(actions):
        raise ValidationError("Choose distinct reviewed actions included in this business plan.")
    role = BusinessRole(business=business)
    old = {}
    if role_id is not None:
        role = BusinessRole.objects.select_for_update().get(pk=role_id, business=business)
        if role.branchroleassignment_set.filter(member__user_id=actor.pk, is_active=True).exists():
            raise PermissionDenied
        old = {"name": role.name, "actions": role.actions}
    if BusinessRole.objects.filter(business=business, name__iexact=name).exclude(pk=role.pk).exists():
        raise ValidationError("That business already has a role with this name.")
    role.name, role.actions = name, sorted(allowed)
    if old == {"name": name, "actions": role.actions}:
        return role
    role.save()
    record(Action.PERMISSION_CHANGE, "core", user=actor, instance=role, old=old,
           new=dict(business_id=business.pk, name=name, actions=role.actions),
           message="Functional role saved.")
    return role


def _active_member(business_id, member_id, branch_id):
    member = BusinessEntityStaffMembership.objects.filter(
        pk=member_id, business_entity_id=business_id, business_entity__is_active=True,
        user__is_active=True, is_active=True, lifecycle_status="active",
        business_entity__primary_owner__is_active=True, user__is_superuser=False,
    ).exclude(user_id=F("business_entity__primary_owner_id")).first()
    if member and UserStoreAssignment.objects.filter(
        user_id=member.user_id, store_id=branch_id, store__business_entity_id=business_id,
        store__is_active=True, is_active=True,
    ).exists():
        return member
    return None


@transaction.atomic
def set_assignment(*, actor, business_id, role_id, member_id, branch_id, active):
    business = _owner(actor, business_id)
    if type(active) is not bool:
        raise ValidationError("An explicit assignment state is required.")
    role = BusinessRole.objects.select_for_update().get(pk=role_id, business=business)
    assignment = BranchRoleAssignment.objects.select_for_update().filter(
        role=role, member_id=member_id, branch_id=branch_id,
        member__business_entity=business, branch__business_entity=business,
    ).first()
    if active:
        member = _active_member(business.pk, member_id, branch_id)
        if not member or member.user_id == actor.pk:
            raise PermissionDenied
        if not role.actions or len(_eligible(business.pk, role.actions)) != len(role.actions):
            raise ValidationError("Review the role before assignment.")
    if assignment is None and not active:
        return None
    if assignment and assignment.is_active == active:
        return assignment
    if assignment is None:
        assignment = BranchRoleAssignment(role=role, member_id=member_id, branch_id=branch_id)
    assignment.is_active = active
    assignment.save()
    record(Action.PERMISSION_CHANGE, "core", user=actor, instance=assignment,
           new=dict(business_id=business.pk, branch_id=branch_id, member_id=member_id,
                    role_id=role.pk, active=active), message="Branch role assignment changed.")
    return assignment


def preview_actions(*, business_id, member_id, branch_id):
    """Internal comparison only. No legacy allows, title grants or user permissions."""
    member = _active_member(business_id, member_id, branch_id)
    if not member:
        return frozenset()
    denied = set(member.permission_overrides.filter(decision="deny").values_list("code", flat=True))
    bundles = BranchRoleAssignment.objects.filter(
        member=member, branch_id=branch_id, branch__business_entity_id=business_id,
        role__business_id=business_id, is_active=True,
    ).values_list("role__actions", flat=True)
    actions = [item for bundle in bundles if isinstance(bundle, list) for item in bundle]
    return frozenset(_eligible(business_id, actions, denied))
