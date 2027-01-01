"""Business-scoped personnel selectors, not yet wired into live authorization."""
from django.core.exceptions import PermissionDenied

from .models import BusinessEntityStaffMembership, BusinessEntityMembership, User, UserStoreAssignment


def eligible_memberships(actor):
    rows = BusinessEntityStaffMembership.objects.filter(
        restricted_login=True, is_active=True, lifecycle_status="active",
        business_entity__is_active=True,
    )
    if not getattr(actor, "is_authenticated", False) or not getattr(actor, "is_active", False):
        return rows.none()
    user = User.objects.filter(pk=actor.pk, is_active=True, is_staff=False,
                               is_superuser=False).first()
    if user is None or user.groups.exists() or user.user_permissions.exists():
        return rows.none()
    # Preserve the existing prohibition on mixed administrative/personnel identities
    # until every legacy authorization consumer has been migrated.
    if BusinessEntityMembership.objects.filter(user=user, is_active=True).exists():
        return rows.none()
    return rows.filter(user=user)


def resolve_personnel(actor, *, business_id, branch_id=None):
    """Resolve exactly one active membership for the requested business.

    A business-only result is not an operational grant. Callers must validate
    the branch, page permission, subscription and record ownership separately.
    """
    if type(business_id) is not int or not 0 < business_id < 2**63:
        raise PermissionDenied("Invalid business.")
    member = eligible_memberships(actor).filter(business_entity_id=business_id).first()
    if member is None:
        raise PermissionDenied("Personnel membership unavailable.")
    if branch_id is not None:
        if type(branch_id) is not int or not 0 < branch_id < 2**63:
            raise PermissionDenied("Invalid branch.")
        if not UserStoreAssignment.objects.filter(
            user_id=member.user_id, store_id=branch_id, is_active=True,
            store__is_active=True, store__business_entity_id=business_id,
        ).exists():
            raise PermissionDenied("Branch unavailable.")
    return member
