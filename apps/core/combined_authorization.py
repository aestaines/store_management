"""Combined page and action authorization.

Shadow mode only. Callers must provide trusted tenant scope.
Authentication assurance, object ownership and workflow
validation remain separate mandatory security boundaries.
"""

from .action_registry import action_for
from .action_authorization import resolve_action_access
from .effective_permissions import GrantDecision
from .page_authorization import resolve_page_access
from .page_action_registry import is_page_action_bound


def resolve_combined_access(
    *,
    actor,
    business_id,
    branch_id,
    page_key,
    module_key,
    resource_code,
    action_code,
):
    """Require both page access and the explicitly bound action."""

    if not business_id or not branch_id:
        return GrantDecision(
            False,
            "missing_scope",
        )

    if not getattr(actor, "is_authenticated", False):
        return GrantDecision(
            False,
            "unauthenticated",
        )

    contract = action_for(
        module_key,
        resource_code,
        action_code,
    )

    if contract is None:
        return GrantDecision(
            False,
            "unknown_action",
        )

    if not is_page_action_bound(
        page_key,
        contract.key,
    ):
        return GrantDecision(
            False,
            "page_action_mismatch",
        )

    page_decision = resolve_page_access(
        actor=actor,
        business_id=business_id,
        branch_id=branch_id,
        page_key=page_key,
    )

    if not page_decision.granted:
        return page_decision

    action_decision = resolve_action_access(
        actor=actor,
        business_id=business_id,
        branch_id=branch_id,
        module_key=contract.module,
        resource_code=contract.resource,
        action_code=contract.action,
    )

    if not action_decision.granted:
        return action_decision

    return GrantDecision(
        True,
        "page_and_action_authorized",
    )


def resolve_combined_actions(
    *,
    actor,
    business_id,
    branch_id,
    page_key,
    contracts,
):
    """Require page access and every explicitly bound action.

    Contracts must originate from trusted server-side operation
    mappings, never directly from submitted permission names.
    """

    if not business_id or not branch_id:
        return GrantDecision(False, "missing_scope")

    if not getattr(actor, "is_authenticated", False):
        return GrantDecision(False, "unauthenticated")

    if not isinstance(contracts, (tuple, list)):
        return GrantDecision(False, "invalid_action_contracts")

    if not contracts:
        return GrantDecision(False, "missing_required_actions")

    from .action_registry import ActionContract

    validated = []
    seen = set()

    for supplied in contracts:
        if not isinstance(supplied, ActionContract):
            return GrantDecision(
                False,
                "invalid_action_contract",
            )

        contract = action_for(
            supplied.module,
            supplied.resource,
            supplied.action,
        )

        if contract is None or contract != supplied:
            return GrantDecision(
                False,
                "unknown_action",
            )

        if not is_page_action_bound(
            page_key,
            contract.key,
        ):
            return GrantDecision(
                False,
                "page_action_mismatch",
            )

        if contract.key in seen:
            return GrantDecision(
                False,
                "duplicate_required_action",
            )

        seen.add(contract.key)
        validated.append(contract)

    page_decision = resolve_page_access(
        actor=actor,
        business_id=business_id,
        branch_id=branch_id,
        page_key=page_key,
    )

    if not page_decision.granted:
        return page_decision

    for contract in validated:
        decision = resolve_action_access(
            actor=actor,
            business_id=business_id,
            branch_id=branch_id,
            module_key=contract.module,
            resource_code=contract.resource,
            action_code=contract.action,
        )

        if not decision.granted:
            return decision

    return GrantDecision(
        True,
        "page_and_actions_authorized",
    )
