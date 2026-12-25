"""Resolve dynamic action contracts from validated operation state.

This module does not authorize requests or retrieve records.
Callers must supply trusted, tenant-scoped database state.
"""

from types import MappingProxyType

from .action_registry import CATALOG, action_for


TOGGLE_RESOURCES = MappingProxyType({
    "catalog:product_toggle": "products",
    "catalog:variant_toggle": "variants",
})


BULK_ACTIONS = MappingProxyType({
    "archive": "bulk_deactivate",
    "restore": "bulk_activate",
})


def resolve_toggle_action(route_name, *, is_active):
    """Resolve a lifecycle action from trusted record state."""
    if not isinstance(route_name, str):
        return None

    if type(is_active) is not bool:
        return None

    resource = TOGGLE_RESOURCES.get(route_name)

    if resource is None:
        return None

    action = "deactivate" if is_active else "activate"

    return action_for(CATALOG, resource, action)


def resolve_bulk_product_action(operation):
    """Resolve an explicitly supported bulk operation."""
    if not isinstance(operation, str):
        return None

    action = BULK_ACTIONS.get(operation)

    if action is None:
        return None

    return action_for(CATALOG, "products", action)


def resolve_conversion_delete_action(*, product_specific):
    """Shared conversions require a separate ownership policy."""
    if product_specific is not True:
        return None

    return action_for(
        CATALOG,
        "product_conversions",
        "delete",
    )
