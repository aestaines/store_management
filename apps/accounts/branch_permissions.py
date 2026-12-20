"""Explicit owner approval for current positions. No global permission grants."""
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.audit_logs.services import Action, record
from apps.core.entitlements import module_status
from apps.core.functional_roles import set_assignment
from apps.core.models import BranchRoleAssignment
from apps.organization.models import PersonnelPositionAssignment
from apps.organization.role_planner import LABELS
from apps.stores.models import Store
from .business_access import business_administration_role
from .models import BusinessEntityStaffMembership, UserStoreAssignment
from .personnel_middleware import validated_personnel_membership

# Each key has its own read-only, branch-filtered handler. POS is still separate.
READ_ACTIONS = {
    "aes.retail.catalog.view": ("catalog", "view_products", ""),
    "aes.retail.inventory.view": ("inventory", "view_inventory", "inventory.view"),
    "aes.retail.sales.view": ("sales", "view_sales", "sales.view"),
}
SIGNER = signing.Signer(salt="accounts.branch-approval")


def appointment_for(member):
    return PersonnelPositionAssignment.objects.filter(
        membership=member, ended_at__isnull=True, position__is_active=True,
        position__business_entity_id=member.business_entity_id,
    ).select_related("position").first()


def branches_for(member):
    ids = UserStoreAssignment.objects.filter(user_id=member.user_id, is_active=True).values("store_id")
    return Store.objects.filter(pk__in=ids, business_entity_id=member.business_entity_id,
                                is_active=True).order_by("name", "pk")


def snapshot(member, branch, role, appointment):
    return dict(owner=member.business_entity.primary_owner_id, member=member.pk, branch=branch.pk,
                role=role.pk, appointment=appointment.pk, position=appointment.position_id,
                revision=role.updated_at.isoformat(), actions=role.actions)


def branch_review(member, branch, appointment):
    assignments = BranchRoleAssignment.objects.filter(
        member=member, branch=branch, role__business_id=member.business_entity_id, is_active=True,
    ).select_related("role")
    existing = {row.role_id: row for row in assignments}
    roles = {}
    if appointment:
        roles = {role.pk: role for role in appointment.position.recommended_roles.filter(
            business_id=member.business_entity_id).order_by("name")}
    cards = []
    for key in roles.keys() | existing.keys():
        row = existing.get(key)
        role = roles.get(key) or row.role
        proposal = snapshot(member, branch, role, appointment) if key in roles else None
        approved = bool(row and proposal and row.approval == proposal)
        revision = row.updated_at.isoformat() if row else None
        token = SIGNER.sign_object([member.pk, branch.pk, role.pk, revision, proposal], compress=True)
        actions = role.actions if isinstance(role.actions, list) else []
        cards.append(dict(role=role, assigned=bool(row), approved=approved, token=token,
                          suggested=bool(proposal), labels=[LABELS.get(a, "Unavailable") for a in actions
                                                           if isinstance(a, str)]))
    return sorted(cards, key=lambda card: card["role"].name)


@transaction.atomic
def decide(actor, member, data):
    from apps.stores.models import BusinessEntity

    business = BusinessEntity.objects.select_for_update().get(pk=member.business_entity_id)
    if business_administration_role(actor, business) != "owner":
        raise PermissionDenied
    member = BusinessEntityStaffMembership.objects.select_for_update().get(pk=member.pk, business_entity=business)
    branch = next((b for b in branches_for(member) if str(b.pk) == data.get("branch")), None)
    if not branch:
        raise PermissionDenied
    appointment = appointment_for(member)
    card = next((c for c in branch_review(member, branch, appointment)
                 if c["token"] == data.get("review")), None)
    if not card:
        raise ValidationError("The branch or position changed. Review again.")
    approve = data.get("action") == "approve"
    if approve:
        if not card["suggested"] or card["approved"] or data.get("confirm") != "yes":
            raise ValidationError("Review and confirm this position role before approval.")
        validated_personnel_membership(member.user)
    elif data.get("action") != "revoke" or not card["assigned"]:
        raise PermissionDenied
    row = set_assignment(actor=actor, business_id=business.pk, role_id=card["role"].pk,
                         member_id=member.pk, branch_id=branch.pk, active=approve)
    if approve:
        row.approval = snapshot(member, branch, card["role"], appointment)
        row.save(update_fields=["approval", "updated_at"])
        record(Action.PERMISSION_CHANGE, "accounts", user=actor, instance=row,
               new=row.approval, message="Owner approved a position role for this branch.")


def live_reads(member, branch, cards):
    """Only fresh, reviewed assignments for a valid restricted account can authorize reads."""
    try:
        if validated_personnel_membership(member.user).pk != member.pk:
            return {}
    except PermissionDenied:
        return {}
    if not branches_for(member).filter(pk=branch.pk).exists():
        return {}
    owner = member.business_entity.primary_owner
    if not owner or business_administration_role(owner, member.business_entity) != "owner":
        return {}
    denied = set(member.permission_overrides.filter(decision="deny").values_list("code", flat=True))
    allowed = {}
    for card in cards:
        if not card["approved"]:
            continue
        for action in card["role"].actions:
            if action not in READ_ACTIONS:
                continue
            module, code, delegate = READ_ACTIONS[action]
            if denied.intersection({code, "accounts." + code, action, delegate}):
                continue
            if module_status(business_id=member.business_entity_id, key="aes.retail." + module,
                             branch_id=branch.pk, operator_id=member.user_id).ready:
                allowed[module] = LABELS[action]
    return allowed
