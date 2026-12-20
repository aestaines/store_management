"""Read-only role labels. Never use presentation data for authorization."""
from collections import defaultdict

from django.db.models import Exists, F, OuterRef, Q

from .business_permissions import DELEGABLE_PERMISSIONS
from .models import BusinessEntityMembership, BusinessEntityStaffMembership, BusinessPermissionGrant


def staff_role_label(role):
    """Keep the persisted membership code stable for imports and authorization."""
    return "User" if role == BusinessEntityStaffMembership.PERSONNEL else role


def business_roles_by_user(user_ids):
    """Fetch active titles per business in two queries for a whole page."""
    rows = defaultdict(list)
    active = dict(user_id__in=user_ids, business_entity__is_active=True, is_active=True)
    grants = BusinessPermissionGrant.objects.filter(
        membership_id=OuterRef("pk"), code__in=DELEGABLE_PERMISSIONS,
    )
    admins = BusinessEntityMembership.objects.filter(**active).filter(
        Q(role="administrator") | Q(role="owner", user_id=F("business_entity__primary_owner_id"))
    ).annotate(has_grants=Exists(grants))
    for user_id, name, role, granted in admins.values_list(
        "user_id", "business_entity__registered_name", "role", "has_grants"
    ):
        rows[user_id].append({
            "business": name,
            "title": "Primary Owner" if role == "owner" else "Business Administrator",
            "pending": role == "administrator" and not granted,
        })
    staff = BusinessEntityStaffMembership.objects.filter(**active, lifecycle_status="active")
    for user_id, name, role in staff.values_list("user_id", "business_entity__registered_name", "role"):
        rows[user_id].append({"business": name, "title": staff_role_label(role), "pending": False})
    return rows
