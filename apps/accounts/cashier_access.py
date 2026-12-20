"""Explicit primary-branch access for staff. No Django group or permission writes."""
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.audit_logs.services import Action, record
from apps.core.entitlements import module_status
from apps.core.models import CashierApproval
from .branch_permissions import appointment_for, branch_review
from .business_access import business_administration_role
from .models import BusinessEntityStaffMembership, UserStoreAssignment
from .personnel_middleware import validated_personnel_membership

POS_ROUTES = frozenset("sales:" + name for name in (
    "pos", "api_terminal_options", "api_terminal_acquire", "api_terminal_heartbeat",
    "api_terminal_release", "api_lookup", "api_search", "api_preview",
    "api_payment_proof_upload", "api_checkout", "receipt",
))
ROUTES = {**dict.fromkeys(POS_ROUTES, "use_pos"), "dashboard:index": "view_dashboard"}
LABELS = {"view_dashboard": "Dashboard", "use_pos": "POS checkout", "apply_discounts": "Manual discounts"}
MODULES = {"view_dashboard": "aes.platform.dashboard", "use_pos": "aes.retail.pos"}
SIGNER = signing.Signer(salt="cashier-access")


def review(member):
    """Rebuild the grant inputs on every request. Older settings have no implicit effect."""
    user = member.user
    if validated_personnel_membership(user).pk != member.pk:
        raise PermissionDenied
    entity = member.business_entity
    owner = entity.primary_owner
    if not owner or business_administration_role(owner, entity) != "owner":
        raise PermissionDenied
    branch = user.store
    assignment = UserStoreAssignment.objects.get(user=user, store=branch, is_active=True)
    appointment = appointment_for(member)
    decisions = dict(member.permission_overrides.filter(code__in=LABELS).values_list("code", "decision"))
    codes = {code for code, value in decisions.items() if value == "allow"}
    sources = []
    if appointment and "use_pos" not in decisions:
        for card in branch_review(member, branch, appointment):
            if card["approved"] and "aes.retail.pos.open" in card["role"].actions:
                codes.add("use_pos")
                sources.append(card["token"])
    if "use_pos" not in codes:
        codes.discard("apply_discounts")
    scope = dict(owner=owner.pk, business=entity.pk, member=member.pk, user=user.pk,
                 branch=branch.pk, assignment=assignment.pk, assigned=assignment.updated_at.isoformat(),
                 appointment=appointment.pk if appointment else None,
                 position=appointment.position_id if appointment else None)
    snapshot = dict(scope, decisions=decisions, sources=sorted(sources), codes=sorted(codes))
    saved = CashierApproval.objects.filter(member=member).first()
    token = SIGNER.sign_object([snapshot, saved.updated_at.isoformat() if saved else None], compress=True)
    confirmed = bool(saved and saved.snapshot == snapshot)
    live, rows = set(), []
    for code, label in LABELS.items():
        if code not in codes:
            reason = "Denied" if decisions.get(code) == "deny" else "Not selected"
            if code == "apply_discounts" and decisions.get(code) == "allow":
                reason = "Requires POS checkout"
        elif code == "apply_discounts":
            reason = "" if "use_pos" in live else "Requires active POS checkout"
        else:
            status = module_status(business_id=entity.pk, branch_id=branch.pk,
                                   operator_id=user.pk, key=MODULES[code])
            if not status.entitled:
                reason = "Check subscription and dependencies · " + status.reason.replace("_", " ")
            elif not status.ready:
                reason = "Setup required · " + ", ".join(s.replace("_", " ") for s in status.missing)
            else:
                reason = "" if confirmed else "Ready for owner review"
        if not reason:
            live.add(code)
        rows.append((label, reason))
    return dict(branch=branch, token=token, snapshot=snapshot, live=live, rows=rows,
                confirmed=confirmed, saved=bool(saved))


@transaction.atomic
def apply_review(actor, member, token, revoke=False):
    from apps.stores.models import BusinessEntity
    BusinessEntity.objects.select_for_update().get(pk=member.business_entity_id)
    member = BusinessEntityStaffMembership.objects.select_for_update().get(pk=member.pk)
    if business_administration_role(actor, member.business_entity) != "owner":
        raise PermissionDenied
    state = review(member)
    if token != state["token"]:
        raise ValidationError("Cashier settings changed. Reload and review again.")
    if not revoke and not state["snapshot"]["codes"]:
        raise ValidationError("Choose Dashboard or POS access first.")
    previous = CashierApproval.objects.filter(member=member).first()
    snapshot = {} if revoke else state["snapshot"]
    if revoke:
        CashierApproval.objects.filter(member=member).delete()
    else:
        CashierApproval.objects.update_or_create(member=member, defaults={"snapshot": snapshot})
    record(Action.PERMISSION_CHANGE, "accounts", user=actor, instance=member,
           old=previous.snapshot if previous else {}, new=snapshot,
           message="Cashier access revoked." if revoke else "Primary branch cashier access approved.")


def live_for(user):
    try:
        return review(validated_personnel_membership(user))["live"]
    except (PermissionDenied, UserStoreAssignment.DoesNotExist):
        return set()


def landing(user):
    live = live_for(user)
    if "view_dashboard" in live:
        return "dashboard:index"
    return "sales:pos" if "use_pos" in live else "accounts:profile"
