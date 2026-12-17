"""Read-only pending personnel readiness; never activates accounts."""
from .models import BusinessEntityMembership, BusinessEntityStaffMembership, UserStoreAssignment
from .business_permission_service import has_business_permission
from django.core.exceptions import PermissionDenied


def staff_activation_readiness(*, actor, membership):
    membership = BusinessEntityStaffMembership.objects.select_related(
        "user", "business_entity"
    ).get(pk=membership.pk)
    entity, user = membership.business_entity, membership.user
    if not has_business_permission(actor, entity, "staff_access.manage"):
        raise PermissionDenied
    assignments = UserStoreAssignment.objects.filter(user=user, is_active=True)
    eligible = assignments.filter(store__business_entity=entity, store__is_active=True)
    checks = [
        ("Pending membership", membership.lifecycle_status == "pending" and not membership.is_active),
        ("Disabled login and unusable password", not user.is_active and not user.has_usable_password()),
        ("Non-platform identity", not user.is_staff and not user.is_superuser and not user.groups.exists() and not user.user_permissions.exists()),
        ("Active business", entity.is_active),
        ("Employee ID", bool((membership.employee_id or "").strip())),
        ("Permitted staff role", membership.role in dict(membership._meta.get_field("role").choices)),
        ("At least one eligible branch", eligible.exists()),
        ("Primary branch assigned", eligible.filter(store_id=user.store_id).exists()),
        ("No foreign or inactive branch assignments", not assignments.exclude(pk__in=eligible.values("pk")).exists()),
        ("No other business memberships", not BusinessEntityMembership.objects.filter(user=user).exists() and not BusinessEntityStaffMembership.objects.filter(user=user).exclude(pk=membership.pk).exists()),
    ]
    return {"checks": checks, "configuration_ready": all(passed for _, passed in checks),
            "activation_allowed": False}
