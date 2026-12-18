"""Personnel permission configuration only; not an operational authorization API.

Do not use this resolver to bypass tenant, branch, account or middleware checks.
"""
from .roles import ROLE_PERMISSIONS, MANAGER, CASHIER, INVENTORY, PURCHASING, ACCOUNTANT
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from apps.audit_logs.services import Action, record
from apps.stores.models import BusinessEntity
from .business_access import can_manage_business_administrators
from .models import (PersonnelPermissionOverride, BusinessEntityStaffMembership,
                     BusinessEntityMembership, User)

STAFF_ROLES = (MANAGER, CASHIER, INVENTORY, PURCHASING, ACCOUNTANT)
# Explicitly exclude administrative and regulatory capabilities.
ELIGIBLE_CODES = frozenset({
    "view_dashboard", "use_pos", "apply_discounts", "view_products",
    "manage_products", "view_cost_price", "view_inventory", "manage_inventory",
    "receive_stock", "manage_suppliers", "manage_purchases", "approve_purchases",
    "manage_customers", "view_sales", "manage_sales_returns", "manage_expenses",
    "view_reports", "view_financial_reports", "verify_payment_proofs",
})


def configured_permissions(membership):
    """Return configured permissions, including for pending staff, for review only."""
    if membership.role not in STAFF_ROLES:
        return frozenset()
    result = set(ROLE_PERMISSIONS[membership.role]) & ELIGIBLE_CODES
    for code, decision in membership.permission_overrides.values_list("code", "decision"):
        if code not in ELIGIBLE_CODES:
            continue
        if decision == PersonnelPermissionOverride.Decision.ALLOW:
            result.add(code)
        else:
            result.discard(code)
    return frozenset(result)


@transaction.atomic
def replace_staff_overrides(*, actor, business_entity, membership_id, overrides):
    """Owner/platform-only configuration until delegated grant limits are defined."""
    entity = BusinessEntity.objects.select_for_update().filter(
        pk=getattr(business_entity, "pk", business_entity), is_active=True,
    ).first()
    actor = User.objects.select_for_update().filter(pk=actor.pk, is_active=True).first()
    if entity is None or actor is None or not can_manage_business_administrators(actor, entity):
        raise PermissionDenied("Only the owner or platform may configure personnel permissions.")
    member = BusinessEntityStaffMembership.objects.select_for_update().filter(
        pk=membership_id, business_entity=entity,
    ).first()
    if member is None or member.user_id == actor.pk or member.role not in STAFF_ROLES:
        raise ValidationError("Choose eligible personnel in this business.")
    target = User.objects.select_for_update().get(pk=member.user_id)
    if (target.is_superuser or target.is_staff or target.groups.exists()
            or target.user_permissions.exists()
            or BusinessEntityMembership.objects.filter(user=target).exists()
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
    if previous != overrides:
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
