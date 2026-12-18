"""Read-only business personnel selectors."""
from django.db.models import Q
from django.utils import timezone
from apps.accounts.business_access import business_entities_for_user
from apps.accounts.models import BusinessEntityStaffMembership


def personnel_for_user(actor, *, business_entity_id=None, search="", role="", status=""):
    """Return only memberships in businesses the actor administers."""
    qs = BusinessEntityStaffMembership.objects.filter(
        business_entity__in=business_entities_for_user(actor)
    ).select_related("business_entity", "user").order_by(
        "business_entity__registered_name", "user__username", "pk"
    )
    if business_entity_id is not None:
        qs = qs.filter(business_entity_id=business_entity_id)
    if search:
        qs = qs.filter(Q(employee_id__icontains=search) | Q(user__username__icontains=search) |
                       Q(user__first_name__icontains=search) |
                       Q(user__last_name__icontains=search) |
                       Q(user__email__icontains=search))
    if role:
        qs = qs.filter(role=role)
    if status == "pending":
        qs = qs.filter(lifecycle_status="pending", is_active=False, invitation__isnull=True)
    elif status == "invited":
        qs = qs.filter(lifecycle_status="pending", is_active=False, invitation__expires_at__gt=timezone.now())
    elif status == "expired":
        qs = qs.filter(lifecycle_status="pending", is_active=False, invitation__expires_at__lte=timezone.now())
    elif status == "active":
        qs = qs.filter(is_active=True)
    elif status == "inactive":
        qs = qs.filter(is_active=False).exclude(lifecycle_status="pending")
    return qs
