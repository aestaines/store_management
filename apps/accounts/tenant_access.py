"""Strict operational scope for the future tenant authorization cutover.

Not a replacement for module permissions. Legacy callers are unchanged.
"""
from django.db.models import Q
from apps.stores.models import Warehouse

from apps.accounts.models import BusinessEntityMembership, BusinessEntityStaffMembership
from apps.accounts.store_access import accessible_stores, primary_store


def tenant_stores(user):
    """Require both explicit branch access and valid tenant membership."""
    stores = accessible_stores(user).filter(business_entity__is_active=True)
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return stores.none()
    if user.is_superuser:
        return stores
    administrators = BusinessEntityMembership.objects.filter(
        user_id=user.pk, is_active=True,
    ).values("business_entity_id")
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


def tenant_warehouses(user, store=None):
    """Restrict active warehouses to strict operational branch scope."""
    stores = tenant_stores(user)
    if store is not None:
        stores = stores.filter(pk=getattr(store, "pk", store))
    return Warehouse.objects.filter(is_active=True, store__in=stores).select_related("store")
