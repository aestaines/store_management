"""Internal personnel grant lookup; not yet a complete authorization boundary."""
from dataclasses import dataclass

from apps.accounts.models import User
from apps.organization.models import JobPositionCapability


@dataclass(frozen=True)
class GrantDecision:
    granted: bool
    reason: str


def resolve_personnel_grant(*, actor, business_id, module_key, resource_code, action_code):
    """Resolve explicit active position grants without legacy role fallback.

    Subscription, branch scope and operational readiness must also be checked
    before granting access. Do not use this function alone to authorize views.
    """
    if not all((business_id, module_key, resource_code, action_code)):
        return GrantDecision(False, "missing_scope")
    if not getattr(actor, "is_authenticated", False) or not getattr(actor, "pk", None):
        return GrantDecision(False, "unauthenticated")
    if not User.objects.filter(pk=actor.pk, is_active=True, is_superuser=False).exists():
        return GrantDecision(False, "inactive_or_platform")
    from apps.organization.models import PersonnelPositionAssignment
    assignments = PersonnelPositionAssignment.objects.filter(
        membership__user_id=actor.pk,
        membership__user__is_active=True,
        membership__business_entity_id=business_id,
        membership__business_entity__is_active=True,
        membership__is_active=True,
        membership__lifecycle_status="active",
        membership__restricted_login=False,
        ended_at__isnull=True,
        position__business_entity_id=business_id,
        position__is_active=True,
    )
    from django.db.models import Q
    assignments = assignments.filter(
        Q(unit__isnull=True) | Q(unit__business_entity_id=business_id, unit__is_active=True)
    )
    granted = JobPositionCapability.objects.filter(
        position_id__in=assignments.values("position_id"),
        is_active=True,
        capability__is_active=True,
        capability__resource__is_active=True,
        capability__action__is_active=True,
        capability__resource__module_id=module_key,
        capability__resource__module__available=True,
        capability__resource__module__enabled=True,
        capability__resource__code=resource_code,
        capability__action__code=action_code,
    ).exists()
    return GrantDecision(granted, "explicit_grant" if granted else "no_active_grant")


def resolve_entitled_personnel_grant(*, actor, business_id, module_key, resource_code, action_code):
    """Require both an explicit grant and current subscription entitlement.

    This remains an internal intermediate decision: branch scope and setup
    readiness are not yet enforced here.
    """
    from .entitlements import module_status

    decision = resolve_personnel_grant(
        actor=actor, business_id=business_id, module_key=module_key,
        resource_code=resource_code, action_code=action_code,
    )
    if not decision.granted:
        return decision
    status = module_status(business_id=business_id, key=module_key)
    if not status.entitled:
        return GrantDecision(False, status.reason)
    return GrantDecision(True, "entitled_explicit_grant")


def resolve_personnel_permission(*, actor, business_id, module_key, resource_code,
                                 action_code, branch_id=None):
    """Resolve personnel access with explicit grants, entitlement and branch scope.

    Callers must derive scope from the protected object or trusted route context,
    never from an unrelated client-selected branch. This does not authorize
    individual warehouse, terminal or record identifiers.
    """
    from apps.accounts.models import UserStoreAssignment
    from .entitlements import module_status

    decision = resolve_personnel_grant(
        actor=actor, business_id=business_id, module_key=module_key,
        resource_code=resource_code, action_code=action_code,
    )
    if not decision.granted:
        return decision
    if branch_id is not None and not UserStoreAssignment.objects.filter(
        user_id=actor.pk, user__is_active=True, store_id=branch_id,
        store__business_entity_id=business_id, store__is_active=True,
        is_active=True,
    ).exists():
        return GrantDecision(False, "branch_not_assigned")
    status = module_status(
        business_id=business_id, key=module_key,
        branch_id=branch_id, operator_id=actor.pk,
    )
    if not status.entitled:
        return GrantDecision(False, status.reason)
    if not status.ready:
        return GrantDecision(False, "setup_incomplete")
    return GrantDecision(True, "authorized_personnel")


def resolve_tenant_administration(*, actor, business_id):
    """Resolve tenant administrative membership, not permission for an action.

    Existing delegated administration checks remain mandatory for specific
    management operations. Platform administrators cannot use this tenant path.
    """
    from apps.accounts.business_access import business_administration_role

    if not business_id or not getattr(actor, "is_authenticated", False) or not getattr(actor, "pk", None):
        return GrantDecision(False, "missing_scope_or_actor")
    current = User.objects.filter(pk=actor.pk, is_active=True, is_superuser=False).first()
    if current is None:
        return GrantDecision(False, "inactive_or_platform")
    role = business_administration_role(current, business_id)
    if role not in ("owner", "administrator"):
        return GrantDecision(False, "no_administrative_membership")
    return GrantDecision(True, role)


def resolve_owner_module(*, actor, business_id, module_key, branch_id=None):
    """Resolve owner module entitlement, not record or action authorization.

    A supplied branch must belong to the active owned tenant. Setup readiness
    is deliberately separate so an owner can discover modules needing setup.
    Never use this decision alone to authorize a legacy view or mutation.
    """
    from apps.stores.models import Store
    from .entitlements import module_status

    decision = resolve_tenant_administration(actor=actor, business_id=business_id)
    if not decision.granted:
        return decision
    if decision.reason != "owner":
        return GrantDecision(False, "owner_required")
    if branch_id is not None and not Store.objects.filter(
        pk=branch_id, business_entity_id=business_id, is_active=True,
    ).exists():
        return GrantDecision(False, "invalid_branch_scope")
    status = module_status(business_id=business_id, key=module_key,
                           branch_id=branch_id, operator_id=actor.pk)
    if not status.entitled:
        return GrantDecision(False, status.reason)
    return GrantDecision(True, "entitled_owner")


def resolve_owner_action(*, actor, business_id, module_key, action_code, branch_id=None):
    """Check a declared owner action and readiness, before object-level checks.

    This is not a replacement for tenant-filtered querysets or route-specific
    authorization. In particular, shared legacy records must not be exposed.
    """
    from .entitlements import module_status
    from .module_manifests import PLUGINS

    decision = resolve_owner_module(actor=actor, business_id=business_id,
                                    module_key=module_key, branch_id=branch_id)
    if not decision.granted:
        return decision
    module = next((module for plugin in PLUGINS for module in plugin.modules
                   if f"{plugin.key}.{module.key}" == module_key), None)
    if module is None or not action_code or action_code not in dict(module.actions):
        return GrantDecision(False, "unknown_action")
    status = module_status(business_id=business_id, key=module_key,
                           branch_id=branch_id, operator_id=actor.pk)
    if not status.ready:
        return GrantDecision(False, "setup_incomplete")
    return GrantDecision(True, "owner_action_eligible")
