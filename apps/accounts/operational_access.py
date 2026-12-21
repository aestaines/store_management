"""Shared decisions for activated personnel. Only expose handlers with branch scoping."""
from django.core import signing
from django.core.exceptions import PermissionDenied
from apps.core.capability_resolution import resolve_capabilities
from apps.core.entitlements import deployment_catalog, module_status
from apps.core.models import CashierApproval
from .branch_permissions import appointment_for, branches_for, branch_review, READ_ACTIONS
from .business_access import business_administration_role
from .models import UserStoreAssignment
from .personnel_middleware import validated_personnel_membership

# A single exact action per control. Never expand use_pos to hold/resume.
ACTIONS = {
    "view_dashboard": ("aes.platform.dashboard.view", "Dashboard"),
    "use_pos": ("aes.retail.pos.open", "POS checkout"),
    "apply_discounts": ("aes.retail.pos.discount", "Manual discounts"),
    "view_products": ("aes.retail.catalog.view", "View products"),
    "view_inventory": ("aes.retail.inventory.view", "View stock"),
    "view_sales": ("aes.retail.sales.view", "View sales"),
}
PRIMARY = {"view_dashboard", "use_pos", "apply_discounts"}
POS_ROUTES = frozenset("sales:" + name for name in (
    "pos", "api_terminal_options", "api_terminal_acquire", "api_terminal_heartbeat",
    "api_terminal_release", "api_lookup", "api_search", "api_preview",
    "api_payment_proof_upload", "api_checkout", "receipt",
))
ROUTES = {**dict.fromkeys(POS_ROUTES, "use_pos"), "dashboard:index": "view_dashboard"}


def available(business_id, branch=None, user=None, candidates=None):
    if candidates is not None and not candidates:
        return set(), {}
    catalog = deployment_catalog()
    result, reasons, statuses = set(), {}, {}
    for code, (key, _) in ACTIONS.items():
        if candidates is not None and code not in candidates:
            continue
        module, _, action = key.rpartition(".")
        if catalog.get(module, {}).get("actions", {}).get(action) != "accounts." + code:
            reasons[code] = "Module unavailable"
            continue
        if module not in statuses:
            statuses[module] = module_status(business_id=business_id, key=module,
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
        scope_for(member, appointment), appointment.position.access_policy if appointment else None,
        CashierApproval.objects.filter(member=member).values_list("snapshot", flat=True).first(),
    ], compress=True)


def approved_defaults(cards):
    actions = {action for card in cards if card["approved"] for action in card["role"].actions
               if isinstance(action, str)}
    return {code for code, (key, _) in ACTIONS.items() if key in actions}


def exceptions(member, scope, decisions, cards):
    # Reuse the existing assignment-bound storage. Old reviews are honored only
    # while their entire signed input still matches, including role revisions.
    saved = CashierApproval.objects.filter(member=member).first()
    if not scope or not saved:
        return set()
    data = saved.snapshot
    if data.get("scope") == scope:
        return {code for code in data["allows"] if decisions.get(code) == "allow"}
    old = {k: v for k, v in decisions.items() if k in PRIMARY}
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
    if appointment:
        if appointment.position.access_policy:
            inherited = position_codes(appointment.position, entity)
        else:
            # Legacy branch approvals authorize scoped reads only. A past
            # checkout revocation must never be reversed on upgrade.
            inherited = approved_defaults(cards) - PRIMARY
        if primary:
            allowed = exceptions(member, scope_for(member, appointment), decisions, cards)
    if not primary:
        inherited -= PRIMARY
    denied = set()
    for code, (key, _) in ACTIONS.items():
        aliases = {code, "accounts." + code, key, READ_ACTIONS.get(key, (None, None, ""))[2]}
        if any(decisions.get(alias) == "deny" for alias in aliases):
            denied.add(code)
    eligible, reasons = available(entity.pk, branch, user, inherited | allowed)
    live = set(resolve_capabilities(eligible=eligible, inherited=inherited, allowed=allowed, denied=denied))
    if "use_pos" not in live:
        live.discard("apply_discounts")
        reasons.setdefault("apply_discounts", "Requires POS checkout")
    reads = {module: ACTIONS[code][1] for module, code, _ in READ_ACTIONS.values() if code in live}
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
    if "view_dashboard" in live:
        return "dashboard:index"
    if "use_pos" in live:
        return "sales:pos"
    return "accounts:my_permissions" if live else "accounts:profile"
