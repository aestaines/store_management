"""Temporary fail-closed boundary for newly activated personnel."""
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from .models import BusinessEntityStaffMembership, BusinessEntityMembership, UserStoreAssignment

ALLOWED_VIEWS = frozenset({
    "accounts:my_permissions", "accounts:branch_records", "accounts:staff_expense", "accounts:staff_expense_edit", "accounts:staff_stock", "accounts:staff_order",
    "core:communications", "core:messages", "core:chat_file",
    "accounts:profile", "accounts:appearance", "accounts:profile_photo", "accounts:profile_photo_update", "accounts:logout", "accounts:password_change",
    "accounts:otp_preference", "accounts:otp_disable_start", "accounts:otp_disable_verify",
    "accounts:sessions", "accounts:session_revoke", "accounts:session_revoke_others",
})


def is_restricted_personnel(user):
    return user.is_authenticated and BusinessEntityStaffMembership.objects.filter(
        Q(restricted_login=True) | Q(lifecycle_status="pending"), user_id=user.pk,
    ).exists()


class RestrictedPersonnelMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not is_restricted_personnel(request.user):
            return None
        if request.resolver_match.view_name == "accounts:logout":
            return None
        from .operational_access import ROUTES, resolve

        member = validated_personnel_membership(request.user)
        name = request.resolver_match.view_name
        from apps.core.page_pilot_policy import pilot_enabled_for
        pilot = pilot_enabled_for(request.user, name)
        if pilot:
            from apps.core.page_request_access import resolve_branch_request_access
            if not resolve_branch_request_access(request).granted:
                raise PermissionDenied
        from apps.core.inventory_overview_pilot import enabled as inventory_pilot_enabled
        reviewed_inventory_route = inventory_pilot_enabled() and name in {
            "stores:workspace_switch", "stores:workspace_search", "inventory:overview",
        }
        from apps.catalog.secure_products import enabled as catalog_enabled, REVIEWED as CATALOG_ROUTES
        reviewed_catalog_route = catalog_enabled() and (
            name in CATALOG_ROUTES or name in {"stores:workspace_switch", "stores:workspace_search"}
        )
        reviewed_route = reviewed_inventory_route or reviewed_catalog_route
        if not pilot and not reviewed_route and name not in ALLOWED_VIEWS and name not in ROUTES:
            raise PermissionDenied
        try:
            state = resolve(member)
            request.operational_access = state["live"]
            request.personnel_state = state
        except (PermissionDenied, UserStoreAssignment.DoesNotExist):
            request.operational_access = set()
        # Keep legacy navigation state for unrelated pages, but never use it
        # to override the reviewed pilot authorization decision.
        if not pilot and not reviewed_route and name in ROUTES and ROUTES[name] not in request.operational_access:
            raise PermissionDenied
        return None


def validated_personnel_membership(user):
    """Fail closed unless the restricted identity and branch scope are consistent."""
    if not getattr(user, 'is_authenticated', False):
        raise PermissionDenied
    memberships = BusinessEntityStaffMembership.objects.filter(user_id=user.pk)
    if (not user.is_active or memberships.count() != 1
            or not memberships.filter(restricted_login=True, is_active=True,
                lifecycle_status="active", business_entity__is_active=True).exists()):
        raise PermissionDenied
    member = memberships.get()
    assignments = UserStoreAssignment.objects.filter(user=user, is_active=True)
    eligible = assignments.filter(store__business_entity_id=member.business_entity_id, store__is_active=True)
    if (user.is_staff or user.is_superuser or user.groups.exists()
            or user.user_permissions.exists()
            or BusinessEntityMembership.objects.filter(user=user, is_active=True).exists()
            or not eligible.filter(store_id=user.store_id).exists()
            or assignments.exclude(pk__in=eligible.values("pk")).exists()):
        raise PermissionDenied
    return member
