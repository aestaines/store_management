"""Transaction-scoped authorization for protected ERP operations.

Callers must supply trusted server-side scope and action contracts.
Object ownership and workflow validation remain mandatory.
"""

from contextlib import contextmanager

from django.core.exceptions import PermissionDenied

from .action_registry import action_for
from .authorization_scope import valid_scope_id
from .combined_authorization import resolve_combined_actions
from .page_registry import BY_KEY
from .page_action_registry import is_page_action_bound
from .runtime_module_security import coordinated_runtime_transaction


@contextmanager
def authorized_runtime_transaction(
    *,
    actor,
    business_id,
    branch_id,
    page_key,
    contracts,
    additional_modules=(),
):
    """Authorize protected actions while holding coordination locks."""

    if (
        not getattr(actor, "is_authenticated", False)
        or not actor.is_active
        or actor.is_superuser
        or actor.is_staff
    ):
        raise PermissionDenied("Invalid operational account.")

    if not valid_scope_id(business_id):
        raise PermissionDenied("Invalid business scope.")

    if not valid_scope_id(branch_id):
        raise PermissionDenied("Invalid branch scope.")

    if not isinstance(page_key, str):
        raise PermissionDenied("Invalid operational page.")

    page = BY_KEY.get(page_key)

    if page is None:
        raise PermissionDenied("Unknown operational page.")

    if not isinstance(contracts, (tuple, list)) or not contracts:
        raise PermissionDenied("Missing operational actions.")

    from .action_registry import ActionContract

    validated = []
    seen = set()
    # Trusted server-only optional dependency locks; these do not confer grants.
    modules = {page.module, *additional_modules}

    for supplied in contracts:
        if not isinstance(supplied, ActionContract):
            raise PermissionDenied("Invalid action contract.")

        contract = action_for(
            supplied.module,
            supplied.resource,
            supplied.action,
        )

        if contract is None or contract != supplied:
            raise PermissionDenied("Unknown operational action.")

        if not is_page_action_bound(page_key, contract.key):
            raise PermissionDenied("Page and action mismatch.")

        if contract.key in seen:
            raise PermissionDenied("Duplicate operational action.")

        seen.add(contract.key)
        validated.append(contract)
        modules.add(contract.module)

    with coordinated_runtime_transaction(
        business_id,
        tuple(sorted(modules)),
    ) as business:

        decision = resolve_combined_actions(
            actor=actor,
            business_id=business.pk,
            branch_id=branch_id,
            page_key=page_key,
            contracts=tuple(validated),
        )

        if not decision.granted:
            raise PermissionDenied(
                "Operational authorization denied."
            )

        yield business
