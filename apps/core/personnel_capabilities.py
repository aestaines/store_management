"""Read-only shadow resolver for restricted personnel.

Not yet a runtime authorization boundary. Existing position recommendations
are proposals, so this result must not grant live access until migration
and owner consent are implemented.
"""
from django.core.exceptions import PermissionDenied

from apps.accounts.personnel_middleware import validated_personnel_membership
from apps.accounts.models import UserStoreAssignment
from apps.organization.models import PersonnelPositionAssignment
from .capability_resolution import resolve_capabilities
from .entitlements import deployment_catalog, module_status
from .functional_roles import REVIEWED


def position_capability_preview(*, user, business_id, branch_id):
    try:
        member = validated_personnel_membership(user)
    except PermissionDenied:
        return frozenset()
    if member.business_entity_id != business_id:
        return frozenset()
    if not UserStoreAssignment.objects.filter(
        user=user, store_id=branch_id, store__business_entity_id=business_id,
        store__is_active=True, is_active=True,
    ).exists():
        return frozenset()

    appointments = list(PersonnelPositionAssignment.objects.filter(
        membership=member, ended_at__isnull=True, position__is_active=True,
        position__business_entity_id=business_id,
    ).select_related("position")[:2])
    if len(appointments) != 1:
        return frozenset()
    bundles = appointments[0].position.recommended_roles.filter(
        business_id=business_id,
    ).values_list("actions", flat=True)
    inherited = {action for bundle in bundles if isinstance(bundle, list)
                 for action in bundle if isinstance(action, str)}
    overrides = list(member.permission_overrides.values_list("code", "decision"))
    eligible, allowed, denied = set(), set(), set()
    for module, definition in deployment_catalog().items():
        for action, legacy in definition["actions"].items():
            key = module + "." + action
            if key not in REVIEWED:
                continue
            aliases = {key, legacy, (legacy or "").removeprefix("accounts."),
                       definition["delegates"].get(action)} - {None, ""}
            if any(code in aliases and decision == "deny" for code, decision in overrides):
                denied.add(key)
            # Only explicit canonical grants are previewed; broad legacy
            # allows must not silently expand into multiple actions.
            if (key, "allow") in overrides:
                allowed.add(key)
            if module_status(business_id=business_id, key=module,
                             branch_id=branch_id, operator_id=user.pk).ready:
                eligible.add(key)
    return resolve_capabilities(eligible=eligible, inherited=inherited,
                                allowed=allowed, denied=denied)
