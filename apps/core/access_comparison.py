"""Read-only personnel migration evidence. Never use a comparison as a grant."""
from dataclasses import dataclass

from django.core.exceptions import PermissionDenied

from apps.accounts.models import BusinessEntityStaffMembership, User
from apps.accounts.personnel_middleware import is_restricted_personnel, validated_personnel_membership
from apps.accounts.tenant_access import tenant_stores
from .entitlements import module_status
from .functional_roles import REVIEWED, preview_actions
from .module_manifests import PLUGINS
from .scope import scoped_store_id


PERMISSIONS = {
    f"{plugin.key}.{module.key}.{action}": permission
    for plugin in PLUGINS for module in plugin.modules for action, permission in module.actions
    if permission
}


@dataclass(frozen=True)
class Comparison:
    action: str
    legacy_permission: bool
    legacy_filter_matches: bool
    restricted_login: bool
    proposed: bool
    reason: str
    missing: tuple = ()

    @property
    def legacy_candidate(self):
        return self.legacy_permission and self.legacy_filter_matches and not self.restricted_login


def compare_access(*, operator_id, business_id, branch_id, action):
    if action not in REVIEWED or action not in PERMISSIONS:
        raise ValueError("Choose a reviewed personnel action.")
    user = User.objects.get(pk=operator_id)
    restricted = is_restricted_personnel(user)
    store_id = scoped_store_id(user)
    baseline = dict(
        action=action, legacy_permission=user.has_perm(PERMISSIONS[action]),
        legacy_filter_matches=store_id is None or store_id == branch_id,
        restricted_login=restricted,
    )

    def result(reason, missing=()):
        return Comparison(**baseline, proposed=reason == "ready", reason=reason, missing=missing)

    if not user.is_active or user.is_superuser:
        return result("ineligible_operator")
    if restricted:
        try:
            validated_personnel_membership(user)
        except PermissionDenied:
            return result("invalid_identity")
    member = BusinessEntityStaffMembership.objects.filter(
        user_id=user.pk, business_entity_id=business_id, is_active=True, lifecycle_status="active",
    ).first()
    if not member or not tenant_stores(user).filter(pk=branch_id, business_entity_id=business_id).exists():
        return result("outside_scope")
    status = module_status(business_id=business_id, branch_id=branch_id, operator_id=user.pk,
                           key=action.rsplit(".", 1)[0])
    if not status.ready:
        return result(status.reason, status.missing)
    if action not in preview_actions(business_id=business_id, member_id=member.pk, branch_id=branch_id):
        return result("no_effective_role")
    return result("ready")
