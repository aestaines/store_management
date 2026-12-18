"""Explicit staff authorization foundation; no global Django permission grants.

Operational views must separately enforce object-level tenant/branch scoping.
No route is enabled merely by adding a configured permission.
"""
from django.core.exceptions import PermissionDenied

from .personnel_middleware import validated_personnel_membership
from .staff_permissions import configured_permissions
from .tenant_access import tenant_stores


def require_personnel_permission(user, code, *, store):
    member = validated_personnel_membership(user)
    if code not in configured_permissions(member):
        raise PermissionDenied
    if store is None or not tenant_stores(user).filter(
        pk=getattr(store, "pk", store), business_entity_id=member.business_entity_id
    ).exists():
        raise PermissionDenied
    return member
