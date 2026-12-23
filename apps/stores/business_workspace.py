"""Shadow workspace selectors; not a replacement for live route authorization."""
from django.core.exceptions import PermissionDenied

from apps.accounts.business_access import business_entities_for_user
from apps.accounts.models import User
from apps.accounts.personnel_middleware import (
    is_restricted_personnel, validated_personnel_membership,
)
from apps.accounts.tenant_access import tenant_stores
from .models import BusinessEntity, Store


def _current_actor(actor):
    if not getattr(actor, "is_authenticated", False) or not getattr(actor, "is_active", False):
        return None
    return User.objects.filter(pk=actor.pk, is_active=True, is_superuser=False).first()


def businesses(actor):
    """List eligible tenants without weakening existing personnel restrictions."""
    rows = BusinessEntity.objects.filter(is_active=True)
    user = _current_actor(actor)
    if user is None or getattr(actor, "is_superuser", False):
        return rows.none()
    if is_restricted_personnel(user):
        try:
            member = validated_personnel_membership(user)
        except PermissionDenied:
            return rows.none()
        rows = rows.filter(pk=member.business_entity_id)
    else:
        rows = rows.filter(pk__in=business_entities_for_user(user).values("pk"))
    return rows.order_by("registered_name", "pk")


def branches(actor, business_id):
    """Operational branches only; owner setup scope is deliberately separate."""
    rows = Store.objects.filter(is_active=True, business_entity__is_active=True)
    if not businesses(actor).filter(pk=business_id).exists():
        return rows.none()
    return rows.filter(
        business_entity_id=business_id, pk__in=tenant_stores(actor).values("pk"),
    ).order_by("name", "pk")
