"""Temporary fail-closed boundary for newly activated personnel."""
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from .models import BusinessEntityStaffMembership, BusinessEntityMembership, UserStoreAssignment

ALLOWED_VIEWS = frozenset({
    "accounts:my_permissions", "accounts:branch_records", "accounts:staff_expense", "accounts:staff_expense_edit", "accounts:staff_stock", "accounts:staff_order",
    "core:help_center", "core:communications", "core:messages", "core:chat_file",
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

        name = request.resolver_match.view_name
        from apps.customers.portal_policy import enabled as portal_enabled, BUYER_ROUTES
        if portal_enabled() and name in BUYER_ROUTES:
            validated_business_personnel_membership(request.user)
            return None
        from apps.stores.business_workspace_entry import enabled, ENTRY_ROUTES
        if enabled() and name == "core:notifications" and request.GET.get("actions") == "1":
            validated_personnel_membership(request.user)
            return None
        if enabled() and name in ENTRY_ROUTES:
            # These routes select and display business context only.
            validated_business_personnel_membership(request.user)
            try:
                member = validated_personnel_membership(request.user)
            except PermissionDenied:
                request.business_only_personnel = True
                return None
            try:
                state = resolve(member)
                request.operational_access = state["live"]
                request.personnel_state = state
            except (PermissionDenied, UserStoreAssignment.DoesNotExist):
                request.operational_access = set()
            return None

        member = validated_personnel_membership(request.user)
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
        from apps.core import store_inventory, catalog_config
        reviewed_catalog_route |= catalog_config.enabled() and name in catalog_config.ROUTES
        reviewed_inventory_route |= store_inventory.enabled() and name in store_inventory.ROUTES
        from apps.core import store_sales, store_purchasing
        sales_read = store_sales.enabled() and name in store_sales.ROUTES
        from apps.core import store_pos
        pos_route = store_pos.enabled() and (name in store_pos.ROUTES or name in {
            "sales:cash_collections", "sales:collection_reviews", "sales:drawer_pickup",
            "sales:drawer_activity", "sales:live_pos",
        })
        purchasing = store_purchasing.enabled() and name in store_purchasing.ROUTES
        from apps.core import store_customers
        customers = store_customers.enabled() and name in store_customers.ROUTES
        from apps.core import store_expenses, store_promotions, store_reports, store_treasury, store_obligations, store_commerce
        promotions = store_promotions.enabled() and name in store_promotions.ROUTES
        expense = store_expenses.enabled() and name in store_expenses.ROUTES
        reports = store_reports.enabled() and name in {"reports:index", "reports:report"}
        treasury = store_treasury.enabled() and name in store_treasury.ROUTES
        obligations = store_obligations.enabled() and name in store_obligations.ROUTES
        from apps.customers.branding import ROUTES as BRANDING_ROUTES
        from apps.core.route_action_registry import FULFILLMENT_ROUTES
        commerce = (store_commerce.enabled() and (name in store_commerce.ROUTES
                    or name in {route[0] for route in FULFILLMENT_ROUTES})) or (
            store_customers.enabled() and name in BRANDING_ROUTES)
        reviewed_route = commerce or obligations or treasury or reports or promotions or expense or customers or purchasing or pos_route or sales_read or reviewed_inventory_route or reviewed_catalog_route or (
            enabled() and name in {"stores:workspace_switch", "stores:workspace_search"}
        )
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


def validated_business_personnel_membership(user):
    """Validate restricted employment identity, not operational branch eligibility."""
    from .models import User
    if (not getattr(user, "is_authenticated", False) or not user.is_active
            or user.is_staff or user.is_superuser):
        raise PermissionDenied
    fresh = User.objects.filter(
        pk=user.pk, is_active=True, is_staff=False, is_superuser=False,
    ).first()
    if fresh is None or fresh.groups.exists() or fresh.user_permissions.exists():
        raise PermissionDenied
    if BusinessEntityMembership.objects.filter(user=fresh, is_active=True).exists():
        raise PermissionDenied
    memberships = list(BusinessEntityStaffMembership.objects.filter(user=fresh).select_related("business_entity")[:2])
    if len(memberships) != 1:
        raise PermissionDenied
    member = memberships[0]
    if (not member.restricted_login or not member.is_active
            or member.lifecycle_status != "active" or not member.business_entity.is_active):
        raise PermissionDenied
    # A conflicting active branch assignment is still an invalid identity.
    if UserStoreAssignment.objects.filter(user=fresh, is_active=True).exclude(
        store__business_entity_id=member.business_entity_id,
    ).exists():
        raise PermissionDenied
    return member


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
