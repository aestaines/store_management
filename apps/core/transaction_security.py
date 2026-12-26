"""Shared tenant transaction coordination.

A tenant lock is not an authorization grant.

Only participating writers are coordinated by this lock.
Authentication, permissions, subscription eligibility,
record ownership and workflow validation remain mandatory.
"""

from contextlib import contextmanager

from django.core.exceptions import PermissionDenied
from django.db import connections, transaction

from apps.stores.models import BusinessEntity


def lock_business_for_operation(business_id):
    """Lock one active business inside an existing transaction."""

    if type(business_id) is not int or not 0 < business_id < 2**63:
        raise PermissionDenied("Invalid business scope.")

    connection = connections["default"]

    if not connection.in_atomic_block:
        raise RuntimeError(
            "Business coordination requires an active transaction."
        )

    if not connection.features.has_select_for_update:
        raise RuntimeError(
            "Business coordination requires database row locking."
        )

    business = (
        BusinessEntity.objects.using("default")
        .select_for_update()
        .filter(
            pk=business_id,
            is_active=True,
        )
        .first()
    )

    if business is None:
        raise PermissionDenied(
            "Business scope is unavailable."
        )

    return business


@contextmanager
def coordinated_business_transaction(business_id):
    """Hold the tenant coordination lock until transaction completion."""

    with transaction.atomic(using="default"):
        business = lock_business_for_operation(business_id)
        yield business
