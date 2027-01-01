"""Require business membership and branch access independently of action permissions."""
from django.db.models import Q
from apps.stores.models import Warehouse

from apps.accounts.models import BusinessEntityStaffMembership
from apps.accounts.business_access import business_entities_for_user
from apps.accounts.store_access import accessible_stores, primary_store


def tenant_stores(user, *, workspace_business=None):
    """Only reviewed, business-scoped callers may use current owner authority."""
    if workspace_business is not None:
        from apps.stores.business_workspace_entry import applies_to
        from apps.accounts.business_access import business_administration_role
        from apps.stores.models import Store
        if applies_to(user) and business_administration_role(user, workspace_business) == "owner":
            return Store.objects.filter(
                business_entity_id=workspace_business, business_entity__primary_owner_id=user.pk,
                business_entity__is_active=True, is_active=True,
            )
        return tenant_stores(user).filter(business_entity_id=workspace_business)
    stores = accessible_stores(user).filter(business_entity__is_active=True)
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return stores.none()
    if user.is_superuser:
        return stores
    administrators = business_entities_for_user(user).values("pk")
    staff = BusinessEntityStaffMembership.objects.filter(
        user_id=user.pk, is_active=True, lifecycle_status="active",
    ).values("business_entity_id")
    return stores.filter(
        Q(business_entity_id__in=administrators) | Q(business_entity_id__in=staff)
    )


def tenant_primary_store(user):
    store = primary_store(user)
    if store is None or not tenant_stores(user).filter(pk=store.pk).exists():
        return None
    return store


def tenant_warehouses(user, store=None, *, workspace_business=None):
    """Restrict active warehouses to strict operational branch scope."""
    stores = tenant_stores(user, workspace_business=workspace_business)
    if store is not None:
        stores = stores.filter(pk=getattr(store, "pk", store))
    return Warehouse.objects.filter(is_active=True, store__in=stores).select_related("store")
