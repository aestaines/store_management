"""Revoke individual granular grants without altering shared positions."""

from apps.audit_logs.services import Action, record


def revoke_personnel_granular_overrides(*, actor, membership):
    """Caller must hold the business and membership transaction locks."""
    from django.db import transaction

    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError(
            "Permission revocation requires an active transaction."
        )

    pages = dict(
        membership.page_overrides.values_list(
            "page_id", "decision"
        )
    )
    capabilities = {
        str(key): decision
        for key, decision in
        membership.capability_overrides.values_list(
            "capability_id", "decision"
        )
    }

    if not pages and not capabilities:
        return False

    membership.page_overrides.all().delete()
    membership.capability_overrides.all().delete()

    record(
        Action.PERMISSION_CHANGE,
        "accounts",
        user=actor,
        instance=membership,
        old={
            "page_overrides": pages,
            "capability_overrides": capabilities,
        },
        new={
            "business_entity_id": membership.business_entity_id,
            "page_overrides": {},
            "capability_overrides": {},
        },
        message="Individual granular permissions revoked.",
    )

    return True
