"""Pure granular action override resolution.

This module does not authorize requests or validate tenant scope.
Callers must establish capability eligibility before using it.
"""

from .action_registry import BY_KEY
from .capability_resolution import resolve_capabilities
from .effective_permissions import GrantDecision


def resolve_action_override(
    *,
    capability_key,
    eligible,
    inherited,
    overrides=(),
):
    """Evaluate an exact canonical capability and its overrides.

    Unknown or malformed legacy overrides require separate review.
    Explicit denial takes precedence over individual allowance.
    """

    if (
        not isinstance(capability_key, str)
        or capability_key not in BY_KEY
    ):
        return GrantDecision(False, "unknown_action")

    if eligible is not True:
        return GrantDecision(False, "ineligible_action")

    if type(inherited) is not bool:
        return GrantDecision(False, "invalid_inherited_grant")

    allowed = set()
    denied = set()

    for override in overrides:
        if (
            not isinstance(override, (tuple, list))
            or len(override) != 2
        ):
            return GrantDecision(False, "invalid_override")

        key, decision = override

        if (
            not isinstance(key, str)
            or key not in BY_KEY
        ):
            return GrantDecision(
                False,
                "legacy_override_requires_review",
            )

        if decision not in ("allow", "deny"):
            return GrantDecision(False, "invalid_override")

        if decision == "allow":
            allowed.add(key)
        else:
            denied.add(key)

    effective = resolve_capabilities(
        eligible={capability_key},
        inherited={capability_key} if inherited else set(),
        allowed=allowed,
        denied=denied,
    )

    if capability_key in denied:
        return GrantDecision(False, "individual_action_deny")

    if capability_key not in effective:
        return GrantDecision(False, "no_action_grant")

    if capability_key in allowed:
        return GrantDecision(True, "individual_action_allow")

    return GrantDecision(True, "position_action_grant")
