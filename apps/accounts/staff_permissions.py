"""Personnel permission configuration only; not an operational authorization API.

Do not use this resolver to bypass tenant, branch, account or middleware checks.
"""
from .roles import ROLE_PERMISSIONS, MANAGER, CASHIER, INVENTORY, PURCHASING, ACCOUNTANT
import hashlib
import json
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from apps.audit_logs.services import Action, record
from apps.stores.models import BusinessEntity
from .business_access import business_administration_role
from .business_permission_service import has_business_permission
from .models import (PersonnelPermissionOverride, BusinessEntityStaffMembership,
                     BusinessEntityMembership, User)

from .position_actions import ACTIONS

STAFF_ROLES = (BusinessEntityStaffMembership.PERSONNEL, MANAGER, CASHIER, INVENTORY, PURCHASING, ACCOUNTANT)
# Explicitly exclude administrative and regulatory capabilities.
ELIGIBLE_CODES = frozenset(ACTIONS) | frozenset({
    "view_dashboard", "use_pos", "apply_discounts", "view_products",
    "manage_products", "view_cost_price", "view_inventory", "manage_inventory",
    "receive_stock", "manage_suppliers", "manage_purchases", "approve_purchases",
    "manage_customers", "view_sales", "manage_sales_returns", "manage_expenses",
    "view_reports", "view_financial_reports", "verify_payment_proofs",
})


# Conservative exact capability mappings; unmapped codes remain owner-only.
DELEGATED_OVERRIDE_CAPABILITIES = {
    "adjust_stock": "inventory.adjust",
    "transfer_stock": "inventory.transfer",
    "view_suppliers": "suppliers.manage",
    "submit_purchase": "purchases.manage",
    "view_purchases": "purchases.manage",
    "view_expenses": "expenses.manage",
    "create_expense": "expenses.manage",
    "edit_own_expense": "expenses.manage",
    "view_promotions": "promotions.manage",
    "export_sales_summary": "reports.export",
    "view_inventory": "inventory.view",
    "manage_suppliers": "suppliers.manage",
    "view_sales": "sales.view",
    "manage_sales_returns": "sales.approve_returns",
    "manage_expenses": "expenses.manage",
    "verify_payment_proofs": "payments.verify",
    "view_reports": "reports.view",
}


def editable_override_codes(actor, entity):
    if getattr(actor, "is_superuser", False):
        return frozenset()
    if business_administration_role(actor, entity) == "owner":
        return ELIGIBLE_CODES
    if not has_business_permission(actor, entity, "staff_access.manage"):
        return frozenset()
    return frozenset(code for code, capability in DELEGATED_OVERRIDE_CAPABILITIES.items()
                     if has_business_permission(actor, entity, capability))


def role_defaults(role):
    """Saved platform template, including a deliberately empty group."""
    from django.contrib.auth.models import Group

    if role not in STAFF_ROLES or role not in ROLE_PERMISSIONS:
        return frozenset()
    group = Group.objects.filter(name=role).first()
    if group is None:
        return ELIGIBLE_CODES.intersection(ROLE_PERMISSIONS.get(role, ()))
    return frozenset(group.permissions.filter(
        content_type__app_label="accounts", content_type__model="access", codename__in=ELIGIBLE_CODES,
    ).values_list("codename", flat=True))


def configured_permissions(membership):
    """Return configured permissions, including for pending staff, for review only."""
    if membership.role not in STAFF_ROLES:
        return frozenset()
    result = set(role_defaults(membership.role))
    for code, decision in membership.permission_overrides.values_list("code", "decision"):
        if code not in ELIGIBLE_CODES:
            continue
        if decision == PersonnelPermissionOverride.Decision.ALLOW:
            result.add(code)
        else:
            result.discard(code)
    return frozenset(result)


def configuration_version(role, overrides):
    return hashlib.sha256(json.dumps([role, sorted(role_defaults(role)), overrides], sort_keys=True).encode()).hexdigest()


@transaction.atomic
def replace_staff_overrides(*, actor, business_entity, membership_id, overrides, expected_version=None, publish=False):
    """Replace configuration within the actor’s explicit business grant limits."""
    entity = BusinessEntity.objects.select_for_update().filter(
        pk=getattr(business_entity, "pk", business_entity), is_active=True,
    ).first()
    actor = User.objects.select_for_update().filter(pk=actor.pk, is_active=True).first()
    if entity is None or actor is None:
        raise PermissionDenied("Invalid business or actor.")
    editable = editable_override_codes(actor, entity)
    if not editable:
        raise PermissionDenied("No personnel permission management authority.")
    member = BusinessEntityStaffMembership.objects.select_for_update().filter(
        pk=membership_id, business_entity=entity,
    ).first()
    if member is None or member.user_id == actor.pk or member.role not in STAFF_ROLES:
        raise ValidationError("Choose eligible personnel in this business.")
    target = User.objects.select_for_update().get(pk=member.user_id)
    if (target.is_superuser or target.is_staff or target.groups.exists()
            or target.user_permissions.exists()
            or BusinessEntityMembership.objects.filter(user=target, is_active=True).exists()
            or BusinessEntityStaffMembership.objects.filter(user=target).exclude(pk=member.pk).exists()
            or member.lifecycle_status not in ("pending", "active")
            or member.is_active != (member.lifecycle_status == "active")
            or target.is_active != member.is_active):
        raise ValidationError("Personnel account requires separate review.")
    if not isinstance(overrides, dict) or any(
        code not in ELIGIBLE_CODES or decision not in ("allow", "deny")
        for code, decision in overrides.items()
    ):
        raise ValidationError("Invalid personnel permission override.")
    previous = dict(member.permission_overrides.values_list("code", "decision"))
    from .operational_access import bind_exceptions, edit_version
    version = edit_version(member, previous, actor) if publish else configuration_version(member.role, previous)
    if (publish or expected_version is not None) and expected_version != version:
        raise ValidationError("Permissions or role changed. Reload and review before saving.")
    changed = {code for code in previous.keys() | overrides.keys()
               if previous.get(code) != overrides.get(code)}
    if publish and member.restricted_login and member.is_active:
        from .operational_access import available
        eligible, _ = available(entity.pk)
        editable = editable.intersection(eligible)
    if not changed <= editable:
        raise PermissionDenied("An override exceeds your delegated authority.")
    if publish and member.restricted_login and member.is_active:
        from .personnel_middleware import validated_personnel_membership
        if validated_personnel_membership(target).pk != member.pk:
            raise PermissionDenied
        binding = bind_exceptions(member, editable, previous, overrides)
        if binding:
            record(Action.PERMISSION_CHANGE, "accounts", user=actor, instance=member,
                   new=binding, message="Primary branch permission exceptions saved.")
    if previous != overrides:
        from apps.core.models import CashierApproval
        if not publish and changed.intersection({"use_pos", "view_dashboard", "apply_discounts", "view_inventory", "view_products", "view_sales"}):
            CashierApproval.objects.filter(member=member).delete()
        member.permission_overrides.all().delete()
        PersonnelPermissionOverride.objects.bulk_create([
            PersonnelPermissionOverride(membership=member, code=code, decision=decision)
            for code, decision in sorted(overrides.items())
        ])
        record(Action.PERMISSION_CHANGE, "accounts", user=actor, instance=member,
               old={"overrides": previous},
               new={"overrides": overrides, "business_entity_id": entity.pk},
               message="Personnel permission overrides replaced.")
    return dict(overrides)
