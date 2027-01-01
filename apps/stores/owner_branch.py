"""Saved branch preferences are hints only. They never grant workspace access."""
from apps.accounts.models import BusinessEntityMembership, UserStoreAssignment
from .models import OwnerOperatingBranch


def primary_for_business(user_id, business_id):
    """Keep the legacy primary for staff and businesses without an owner preference."""
    if not user_id or not business_id:
        return None
    assignments = UserStoreAssignment.objects.filter(
        user_id=user_id, user__is_active=True, is_active=True, store__is_active=True,
        store__business_entity_id=business_id, store__business_entity__is_active=True,
    )
    preference = OwnerOperatingBranch.objects.filter(
        business_id=business_id, business__primary_owner_id=user_id, assignment__user_id=user_id,
    ).values_list("assignment_id", flat=True).first()
    if preference:
        if not BusinessEntityMembership.objects.filter(
            user_id=user_id, business_entity_id=business_id, role=BusinessEntityMembership.Role.OWNER,
            is_active=True,
        ).exists():
            return None
        assignments = assignments.filter(pk=preference)
    else:
        from django.db.models import F
        assignments = assignments.filter(store_id=F("user__store_id"))
    return assignments.values_list("store_id", flat=True).first()
