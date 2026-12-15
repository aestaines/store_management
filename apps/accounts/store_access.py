"""Explicit user-to-store access selectors and validation helpers.

Module permissions decide what a user may do. Active store assignments decide
where the user may perform those actions.
"""
from django.db.models import QuerySet

from apps.stores.models import Store, Warehouse

from .models import UserStoreAssignment


def accessible_stores(user) -> QuerySet:
    """Return active stores the user is explicitly allowed to operate in.

    Superusers retain cross-store access. Other users, including users with
    settings-management permissions, must have an active assignment.
    """
    stores = Store.objects.filter(is_active=True)

    if not getattr(user, "is_authenticated", False):
        return stores.none()

    if getattr(user, "is_superuser", False):
        return stores

    assigned_ids = UserStoreAssignment.objects.filter(
        user_id=user.pk,
        is_active=True,
        store__is_active=True,
    ).values("store_id")
    return stores.filter(pk__in=assigned_ids)


def can_access_store(user, store) -> bool:
    """Return whether the user has an active assignment for this store."""
    store_id = getattr(store, "pk", store)
    if not store_id or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return Store.objects.filter(pk=store_id, is_active=True).exists()
    return UserStoreAssignment.objects.filter(
        user_id=user.pk,
        store_id=store_id,
        is_active=True,
        store__is_active=True,
    ).exists()


def accessible_warehouses(user, store=None) -> QuerySet:
    """Return active warehouses within the user's accessible stores.

    When a store is supplied, it must still be within the user's access scope.
    """
    warehouses = Warehouse.objects.filter(
        is_active=True,
        store__is_active=True,
    ).select_related("store")

    stores = accessible_stores(user)
    if store is not None:
        store_id = getattr(store, "pk", store)
        if not stores.filter(pk=store_id).exists():
            return warehouses.none()
        return warehouses.filter(store_id=store_id)
    return warehouses.filter(store__in=stores)


def primary_store(user):
    """Return the user's active primary store only when it is assigned."""
    store_id = getattr(user, "store_id", None)
    if not store_id or not can_access_store(user, store_id):
        return None
    return Store.objects.filter(pk=store_id, is_active=True).first()
