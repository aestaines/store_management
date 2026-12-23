"""Shared decisions for activated personnel. Only expose handlers with branch scoping."""
from django.core import signing
from django.core.exceptions import PermissionDenied
from apps.core.capability_resolution import resolve_capabilities
from apps.core.entitlements import subscription_snapshot, module_status
from apps.core.models import CashierApproval
from .branch_permissions import appointment_for, branches_for, branch_review, READ_ACTIONS
from .business_access import business_administration_role
from .models import UserStoreAssignment
from .personnel_middleware import validated_personnel_membership

from .position_actions import ACTIONS, CONTRACTS, PRIMARY, READS, REQUIRES

POS_ROUTES = frozenset("sales:" + name for name in (
    "pos", "api_terminal_options", "api_terminal_acquire", "api_terminal_heartbeat",
    "api_terminal_release", "api_lookup", "api_search", "api_preview",
    "api_payment_proof_upload", "api_checkout", "receipt",
))
ROUTES = {**dict.fromkeys(POS_ROUTES, "use_pos"), "dashboard:index": "view_dashboard"}


ROUTES.update({"sales:api_hold": "hold_sale", "sales:hold_list": "resume_sale", "sales:hold_resume": "resume_sale"})


def available(business_id, branch=None, user=None, candidates=None, snapshot=None):
    if candidates is not None and not candidates:
        return set(), {}
    snapshot = snapshot or subscription_snapshot(business_id)
    catalog = snapshot[3]
    result, reasons, statuses = set(), {}, {}
    for code, (key, _) in ACTIONS.items():
        if candidates is not None and code not in candidates:
            continue
        module, _, action = key.rpartition(".")
        if catalog.get(module, {}).get("actions", {}).get(action, False) != CONTRACTS[code]:
            reasons[code] = "Module unavailable"
            continue
        if module not in statuses:
            statuses[module] = module_status(business_id=business_id, key=module, snapshot=snapshot,
                branch_id=getattr(branch, "pk", None), operator_id=getattr(user, "pk", None))
        status = statuses[module]
        if not status.entitled:
            reasons[code] = "Subscription · " + status.reason.replace("_", " ")
        elif branch and not status.ready:
            reasons[code] = "Setup required · " + ", ".join(status.missing)
        else:
            result.add(code)
    return result, reasons


def position_codes(position, entity):
    policy = position.access_policy
    if policy.get("owner") != entity.primary_owner_id:
        return set()
    return set(policy.get("codes", ())).intersection(ACTIONS)


# Explicit resource-to-handler contracts. Never infer write authority from
# a module-wide grant or a similarly named resource.
RESOURCE_OPERATIONAL_CONTRACTS = {
    "view_products": ("aes.retail.catalog", "products", "view"),
    "view_inventory": ("aes.retail.inventory", "stock", "view"),
    "view_sales": ("aes.retail.sales", "sales", "view"),
    "view_dashboard": ("aes.platform.dashboard", "dashboard", "view"),
    "use_pos": ("aes.retail.pos", "checkout", "open"),
    "apply_discounts": ("aes.retail.pos", "checkout", "discount"),
    "hold_sale": ("aes.retail.pos", "held_sales", "hold"),
    "resume_sale": ("aes.retail.pos", "held_sales", "resume"),
}


def resource_operational_codes(member, appointment, *, configured=False):
    from apps.organization.models import JobPositionCapability

    if not appointment or appointment.membership_id != member.pk:
        return set()
    if appointment.unit_id and (
        not appointment.unit.is_active
        or appointment.unit.business_entity_id != member.business_entity_id
    ):
        return set()
    grants = JobPositionCapability.objects.filter(
        position_id=appointment.position_id, position__is_active=True,
        position__business_entity_id=member.business_entity_id,
    )
    if not configured:
        grants = grants.filter(
            is_active=True, capability__is_active=True,
            capability__resource__is_active=True, capability__action__is_active=True,
            capability__resource__module__available=True,
            capability__resource__module__enabled=True,
        )
    contracts = set(grants.values_list("capability__resource__module_id",
                  "capability__resource__code", "capability__action__code"))
    return {code for code, contract in RESOURCE_OPERATIONAL_CONTRACTS.items() if contract in contracts}



# Compatibility aliases for the initial read-only registry integration.
RESOURCE_READ_CONTRACTS = RESOURCE_OPERATIONAL_CONTRACTS
resource_read_codes = resource_operational_codes


def scope_for(member, appointment):
    assignment = UserStoreAssignment.objects.filter(user_id=member.user_id, is_active=True,
        store_id=member.user.store_id, store__business_entity_id=member.business_entity_id,
        store__is_active=True).first()
    if not assignment or not appointment:
        return {}
    return dict(owner=member.business_entity.primary_owner_id, business=member.business_entity_id,
                user=member.user_id, member=member.pk, branch=assignment.store_id,
                assignment=assignment.pk, assigned=assignment.updated_at.isoformat(),
                appointment=appointment.pk, position=appointment.position_id)


def edit_version(member, current, actor):
    from .staff_permissions import configuration_version, editable_override_codes
    version = configuration_version(member.role, current)
    if not member.restricted_login or member.lifecycle_status != "active":
        return version
    appointment = appointment_for(member)
    return signing.Signer(salt="staff-access").sign_object([
        version, member.pk, actor.pk, sorted(editable_override_codes(actor, member.business_entity)),
        sorted(available(member.business_entity_id)[0]),
        scope_for(member, appointment), appointment.position.access_policy if appointment else None,
        sorted(resource_operational_codes(member, appointment)), sorted(resource_operational_codes(member, appointment, configured=True)),
        CashierApproval.objects.filter(member=member).values_list("snapshot", flat=True).first(),
    ], compress=True)


def approved_defaults(cards):
    actions = {action for card in cards if card["approved"] for action in card["role"].actions
               if isinstance(action, str)}
    return {code for code, (key, _) in ACTIONS.items() if key in READ_ACTIONS and key in actions}


def exceptions(member, scope, decisions, cards):
    # Reuse the existing assignment-bound storage. Old reviews are honored only
    # while their entire signed input still matches, including role revisions.
    saved = CashierApproval.objects.filter(member=member).first()
    if not scope or not saved:
        return set()
    data = saved.snapshot
    if data.get("scope") == scope:
        return {code for code in data["allows"] if decisions.get(code) == "allow"}
    old = {k: v for k, v in decisions.items() if k in {"view_dashboard", "use_pos", "apply_discounts"}}
    codes = {k for k, v in old.items() if v == "allow"}
    sources = []
    if "use_pos" not in old:
        sources = sorted(c["token"] for c in cards if c["approved"]
                         and "aes.retail.pos.open" in c["role"].actions)
        if sources:
            codes.add("use_pos")
    if "use_pos" not in codes:
        codes.discard("apply_discounts")
    if data == dict(scope, decisions=old, sources=sources, codes=sorted(codes)):
        return codes
    return set()


def bind_exceptions(member, editable, previous, desired):
    """Called inside the locked personnel save. Never publish another actor's choices."""
    appointment = appointment_for(member)
    scope = scope_for(member, appointment)
    if not scope:
        return
    cards = branch_review(member, member.user.store, appointment)
    retained = exceptions(member, scope, previous, cards) - editable
    allows = retained | {k for k in editable.intersection(ACTIONS) if desired.get(k) == "allow"}
    data = {"scope": scope, "allows": sorted(allows)}
    before = CashierApproval.objects.filter(member=member).values_list("snapshot", flat=True).first()
    if data != before and (before or allows):
        CashierApproval.objects.update_or_create(member=member, defaults={"snapshot": data})
        return data


def resolve(member, branch=None):
    user = member.user
    if validated_personnel_membership(user).pk != member.pk:
        raise PermissionDenied
    entity = member.business_entity
    if business_administration_role(entity.primary_owner, entity) != "owner":
        raise PermissionDenied
    branch = branches_for(member).filter(pk=branch.pk if branch else user.store_id).first()
    if not branch:
        raise PermissionDenied
    appointment = appointment_for(member)
    primary = branch.pk == user.store_id
    cards = branch_review(member, branch, appointment)
    decisions = dict(member.permission_overrides.values_list("code", "decision"))
    inherited, allowed = set(), set()
    if appointment and appointment.unit_id and (
        not appointment.unit.is_active or appointment.unit.business_entity_id != entity.pk
    ):
        appointment = None
    if appointment:
        if appointment.position.access_policy:
            inherited = position_codes(appointment.position, entity)
        else:
            # Legacy branch approvals authorize scoped reads only. A past
            # checkout revocation must never be reversed on upgrade.
            inherited = approved_defaults(cards) - PRIMARY
        # Explicit resource records supersede legacy inheritance for the same action.
        inherited -= resource_operational_codes(member, appointment, configured=True)
        inherited |= resource_operational_codes(member, appointment)
        if primary:
            allowed = exceptions(member, scope_for(member, appointment), decisions, cards)
    if not primary:
        inherited -= PRIMARY
    denied = set()
    for code, (key, _) in ACTIONS.items():
        aliases = {code, "accounts." + code, key, READ_ACTIONS.get(key, (None, None, ""))[2]}
        contract = RESOURCE_OPERATIONAL_CONTRACTS.get(code)
        if contract:
            aliases.add(".".join(contract))
        if any(decisions.get(alias) == "deny" for alias in aliases):
            denied.add(code)
    eligible, reasons = available(entity.pk, branch, user, inherited | allowed)
    live = set(resolve_capabilities(eligible=eligible, inherited=inherited, allowed=allowed, denied=denied))
    for code, prerequisite in REQUIRES.items():
        if prerequisite not in live:
            live.discard(code)
            reasons.setdefault(code, "Requires " + ACTIONS[prerequisite][1])
    reads = {module: ACTIONS[code][1] for module, code in READS.items() if code in live}
    rows = []
    for code, (_, label) in ACTIONS.items():
        reason = reasons.get(code, "Off")
        if code in denied:
            reason = "Denied"
        elif not appointment:
            reason = "Assign an active job position"
        elif not primary and code in PRIMARY:
            reason = "Primary branch only"
        elif decisions.get(code) == "allow" and code not in allowed:
            reason = "Save permissions on the primary branch to activate"
        rows.append((label, "" if code in live else reason))
    return dict(branch=branch, appointment=appointment, live=live, reads=reads,
                inherited=inherited, rows=rows, cards=cards)


def landing(user):
    try:
        live = resolve(validated_personnel_membership(user))["live"]
    except PermissionDenied:
        return "accounts:profile"
    from apps.core.page_pilot_policy import pilot_enabled_for
    if pilot_enabled_for(user, "dashboard:index"):
        from apps.core.page_route_authorization import resolve_page_route_access
        from apps.stores.workspace import choices
        branch = choices(user).filter(pk=user.store_id).first()
        if branch and resolve_page_route_access(
            actor=user, business_id=branch.business_entity_id,
            branch_id=branch.pk, route_name="dashboard:index",
        ).granted:
            return "dashboard:index"
        live = live - {"view_dashboard"}
    elif "view_dashboard" in live:
        return "dashboard:index"
    if "use_pos" in live:
        return "sales:pos"
    return "accounts:my_permissions" if live else "accounts:profile"
