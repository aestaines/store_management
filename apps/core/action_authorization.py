"""Centralized branch-scoped action authorization.

Shadow mode until route, page, object and workflow integration
has been reviewed and activated.
"""

from django.core.exceptions import PermissionDenied
from django.db.models import Q

from apps.accounts.business_access import business_administration_role
from apps.accounts.models import User, UserStoreAssignment
from apps.accounts.personnel_middleware import validated_personnel_membership
from apps.organization.models import (
    PersonnelPositionAssignment,
    JobPositionCapability,
)
from apps.stores.models import BusinessEntity, Store

from .action_registry import action_for
from .authorization_scope import valid_scope_id
from .action_security_policy import ActionSecurity, security_classification
from .action_overrides import resolve_action_override
from .effective_permissions import GrantDecision
from .entitlements import module_status
from .models import ResourceCapability


def resolve_action_access(
    *,
    actor,
    business_id,
    branch_id,
    module_key,
    resource_code,
    action_code,
):
    """Resolve a granular action within a trusted branch scope.

    This decision does not replace page authorization,
    protected-object validation or business workflow checks.
    """

    if not business_id or not branch_id:
        return GrantDecision(False, "missing_scope")

    if not valid_scope_id(business_id):
        return GrantDecision(False, "invalid_business_scope")

    if not valid_scope_id(branch_id):
        return GrantDecision(False, "invalid_branch_scope")

    if not getattr(actor, "is_authenticated", False):
        return GrantDecision(False, "unauthenticated")

    current = User.objects.filter(
        pk=actor.pk,
        is_active=True,
        is_superuser=False,
        is_staff=False,
    ).first()

    if current is None:
        return GrantDecision(False, "inactive_or_platform")

    contract = action_for(
        module_key,
        resource_code,
        action_code,
    )

    if contract is None:
        return GrantDecision(False, "unknown_action")

    if not BusinessEntity.objects.filter(
        pk=business_id,
        is_active=True,
    ).exists():
        return GrantDecision(False, "inactive_business")

    if not Store.objects.filter(
        pk=branch_id,
        business_entity_id=business_id,
        is_active=True,
    ).exists():
        return GrantDecision(False, "invalid_branch")

    role = business_administration_role(
        current,
        business_id,
    )

    if role not in (None, "owner", "administrator"):
        return GrantDecision(False, "unsupported_role")

    classification = security_classification(contract.key)

    if classification == ActionSecurity.REVIEW_REQUIRED:
        return GrantDecision(False, "action_requires_review")

    if classification == ActionSecurity.OWNER_CONTROLLED and role != "owner":
        return GrantDecision(False, "owner_controlled_action")

    if role != "owner":
        if not UserStoreAssignment.objects.filter(
            user=current,
            store_id=branch_id,
            store__business_entity_id=business_id,
            store__is_active=True,
            is_active=True,
        ).exists():
            return GrantDecision(False, "branch_not_assigned")

    capability = ResourceCapability.objects.filter(
        resource__module_id=module_key,
        resource__code=resource_code,
        action__code=action_code,
        is_active=True,
        resource__is_active=True,
        action__is_active=True,
        resource__module__available=True,
        resource__module__enabled=True,
    ).first()

    if capability is None:
        return GrantDecision(False, "unavailable_capability")

    status = module_status(
        business_id=business_id,
        key=module_key,
        branch_id=branch_id,
        operator_id=current.pk,
    )

    if not status.entitled:
        return GrantDecision(False, status.reason)

    if not status.ready:
        return GrantDecision(False, "setup_incomplete")

    if role == "owner":
        return GrantDecision(True, "owner_action")

    if role == "administrator":
        return _resolve_administrator_action(
            actor=current,
            business_id=business_id,
            capability=capability,
            contract=contract,
        )

    try:
        member = validated_personnel_membership(current)
    except PermissionDenied:
        return GrantDecision(False, "invalid_personnel_scope")

    if member is None or member.business_entity_id != business_id:
        return GrantDecision(False, "invalid_personnel_scope")

    appointments = list(
        PersonnelPositionAssignment.objects.filter(
            membership=member,
            ended_at__isnull=True,
            position__business_entity_id=business_id,
            position__is_active=True,
        ).filter(
            Q(unit__isnull=True)
            | Q(
                unit__business_entity_id=business_id,
                unit__is_active=True,
            )
        )[:2]
    )

    if len(appointments) != 1:
        return GrantDecision(False, "invalid_position")

    # Individual overrides require a separately reviewed
    # granular capability policy. Fail closed until then.
    if member.permission_overrides.exists():
        return GrantDecision(
            False,
            "individual_overrides_require_review",
        )

    granted = JobPositionCapability.objects.filter(
        position_id=appointments[0].position_id,
        capability=capability,
        is_active=True,
    ).exists()

    overrides = [
        (contract.key, decision)
        for decision in member.capability_overrides.filter(
            capability_id=capability.pk,
        ).values_list("decision", flat=True)
    ]

    return resolve_action_override(
        capability_key=contract.key,
        eligible=True,
        inherited=granted,
        overrides=overrides,
    )


def _resolve_administrator_action(
    *,
    actor,
    business_id,
    capability,
    contract,
):
    """Resolve an explicit administrator action grant.

    Called only after the centralized resolver validates
    account, tenant, branch, capability and subscription scope.
    """
    from apps.accounts.models import BusinessEntityMembership

    from .action_security_policy import is_delegable_action

    if not is_delegable_action(contract.key):
        return GrantDecision(
            False,
            "action_delegation_not_enabled",
        )

    member = BusinessEntityMembership.objects.filter(
        business_entity_id=business_id,
        business_entity__is_active=True,
        user_id=actor.pk,
        role=BusinessEntityMembership.Role.ADMINISTRATOR,
        is_active=True,
        user__is_active=True,
        user__is_staff=False,
        user__is_superuser=False,
    ).exclude(
        business_entity__primary_owner_id=actor.pk,
    ).first()

    if member is None:
        return GrantDecision(
            False,
            "invalid_administrator_membership",
        )

    if not member.capability_grants.filter(
        capability_id=capability.pk,
    ).exists():
        return GrantDecision(
            False,
            "no_administrator_action_grant",
        )

    return GrantDecision(
        True,
        "administrator_action_grant",
    )
