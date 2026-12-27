"""Shadow workspace selectors; not a replacement for live route authorization."""
from django.core.exceptions import PermissionDenied

from apps.core.authorization_scope import valid_scope_id

from apps.accounts.business_access import business_entities_for_user
from apps.accounts.models import User
from apps.accounts.personnel_middleware import (
    is_restricted_personnel, validated_personnel_membership,
    validated_business_personnel_membership,
)
from apps.accounts.tenant_access import tenant_stores
from .models import BusinessEntity, Store


def _current_actor(actor):
    if not getattr(actor, "is_authenticated", False) or not getattr(actor, "is_active", False):
        return None
    if not valid_scope_id(getattr(actor, "pk", None)):
        return None
    return User.objects.filter(
        pk=actor.pk,
        is_active=True,
        is_superuser=False,
        is_staff=False,
    ).first()


def businesses(actor):
    """Existing branch-operational tenant selector."""
    return _businesses(actor, validated_personnel_membership)


def business_context_businesses(actor):
    """Tenant identity for business-only context; never grants branch operations."""
    return _businesses(actor, validated_business_personnel_membership)


def _businesses(actor, validate_personnel):
    rows = BusinessEntity.objects.filter(is_active=True)
    user = _current_actor(actor)
    if user is None or getattr(actor, "is_superuser", False):
        return rows.none()
    if is_restricted_personnel(user):
        try:
            member = validate_personnel(user)
        except PermissionDenied:
            return rows.none()
        rows = rows.filter(pk=member.business_entity_id)
    else:
        rows = rows.filter(pk__in=business_entities_for_user(user).values("pk"))
    return rows.order_by("registered_name", "pk")


def branches(actor, business_id):
    """Validate owner authority or an explicit operational assignment in this business."""
    rows = Store.objects.filter(is_active=True, business_entity__is_active=True)
    if not valid_scope_id(business_id):
        return rows.none()
    user = _current_actor(actor)
    if user is None or not businesses(user).filter(pk=business_id).exists():
        return rows.none()
    return rows.filter(
        business_entity_id=business_id,
        pk__in=tenant_stores(user, workspace_business=business_id).values("pk"),
    ).order_by("name", "pk")
