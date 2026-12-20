"""Explicit user-to-store access selectors and assignment services.

Module permissions decide what a user may do. Active store assignments decide
where the user may perform those actions. The legacy User.store FK remains the
single primary-store pointer during this migration.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, QuerySet

from apps.stores.models import Store, Warehouse

from .models import User, UserStoreAssignment


def _operational_stores():
    # Preserve unregistered legacy branches during the tenant migration.
    return Store.objects.filter(is_active=True).filter(
        Q(business_entity__isnull=True) | Q(business_entity__is_active=True)
    )


def accessible_stores(user) -> QuerySet:
    """Return active stores the user is explicitly allowed to operate in.

    Superusers retain cross-store access. Other users, including users with
    settings-management permissions, must have an active assignment.
    """
    stores = _operational_stores()

    if (not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False)):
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
    if not store_id or (not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False)):
        return False
    if getattr(user, "is_superuser", False):
        return _operational_stores().filter(pk=store_id).exists()
    return accessible_stores(user).filter(pk=store_id).exists()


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
    """Return the user's active primary store only when it is assigned.

    Broad platform access does not replace the explicit assignment required
    for a user's POS duty location, including for superusers.
    """
    store_id = getattr(user, "store_id", None)
    if not store_id or (not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False)):
        return None
    has_active_assignment = UserStoreAssignment.objects.filter(
        user_id=user.pk,
        store_id=store_id,
        is_active=True,
        store__is_active=True,
    ).exists()
    if not has_active_assignment:
        return None
    return _operational_stores().filter(pk=store_id).first()


@transaction.atomic
def assign_user_to_store(user, store, *, make_primary=False):
    """Create/reactivate an assignment and establish a primary when needed.

    The first active assignment becomes primary. Additional assignments do
    not silently change an existing valid primary.
    """
    if not getattr(user, "pk", None):
        raise ValidationError("Save the user before assigning stores.")
    store_id = getattr(store, "pk", store)
    selected_store = Store.objects.select_for_update().filter(
        pk=store_id, is_active=True
    ).first()
    if selected_store is None:
        raise ValidationError("Only an active store can be assigned.")

    locked_user = User.objects.select_for_update().get(pk=user.pk)
    assignment, _ = UserStoreAssignment.objects.update_or_create(
        user=locked_user,
        store=selected_store,
        defaults={"is_active": True},
    )
    current_primary_is_valid = bool(
        locked_user.store_id
        and UserStoreAssignment.objects.filter(
            user=locked_user,
            store_id=locked_user.store_id,
            is_active=True,
            store__is_active=True,
        ).exists()
    )
    if make_primary or not current_primary_is_valid:
        if locked_user.store_id and locked_user.store_id != selected_store.pk:
            from apps.core.models import CashierApproval
            CashierApproval.objects.filter(member__user=locked_user).delete()
        locked_user.store = selected_store
        locked_user.save(update_fields=["store"])
    user.store_id = locked_user.store_id
    return assignment


@transaction.atomic
def set_primary_store(user, store):
    """Set the primary only to a store with an active assignment."""
    if not getattr(user, "pk", None):
        raise ValidationError("Save the user before selecting a primary store.")
    store_id = getattr(store, "pk", store)
    locked_user = User.objects.select_for_update().get(pk=user.pk)
    assignment = UserStoreAssignment.objects.select_for_update().filter(
        user=locked_user,
        store_id=store_id,
        is_active=True,
        store__is_active=True,
    ).select_related("store").first()
    if assignment is None:
        raise ValidationError("The selected store is not an active assignment for this user.")
    if locked_user.store_id and locked_user.store_id != assignment.store_id:
        from apps.core.models import CashierApproval
        CashierApproval.objects.filter(member__user=locked_user).delete()
    locked_user.store = assignment.store
    locked_user.save(update_fields=["store"])
    user.store_id = locked_user.store_id
    return assignment.store


@transaction.atomic
def deactivate_store_assignment(user, store):
    """Deactivate an assignment and move the primary if it is being removed."""
    if not getattr(user, "pk", None):
        raise ValidationError("Save the user before changing store assignments.")
    store_id = getattr(store, "pk", store)
    locked_user = User.objects.select_for_update().get(pk=user.pk)
    assignment = UserStoreAssignment.objects.select_for_update().filter(
        user=locked_user, store_id=store_id, is_active=True
    ).first()
    if assignment is None:
        raise ValidationError("No active assignment exists for the selected store.")

    from apps.core.functional_roles import revoke_departing_roles
    revoke_departing_roles(user_id=locked_user.pk, branch_id=assignment.store_id)
    assignment.is_active = False
    assignment.save(update_fields=["is_active", "updated_at"])

    if locked_user.store_id == assignment.store_id:
        replacement = UserStoreAssignment.objects.filter(
            user=locked_user, is_active=True, store__is_active=True
        ).select_related("store").order_by("store__name", "store_id").first()
        locked_user.store = replacement.store if replacement else None
        locked_user.save(update_fields=["store"])
    user.store_id = locked_user.store_id
    return assignment
