"""Buyer access requires an explicit seller opt-in and live plan entitlement."""
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import models
from django.shortcuts import get_object_or_404

from apps.core.action_registry import COMMERCE
from apps.core.entitlements import module_status
from apps.core import store_commerce
from apps.customers import discovery_policy, portal_policy
from apps.customers.models import CustomerRelationship
from .models import StorefrontOrdering


def history_enabled(actor):
    return bool(settings.ERP_COMMERCE_ENABLED and portal_policy.buyer_allowed(actor))


def buyer(actor):
    if not history_enabled(actor):
        raise PermissionDenied


def buyer_storefront(pk):
    from apps.customers.discovery_views import seller
    row = seller(None, pk)
    if not store_commerce.enabled() or not store_commerce.synchronized():
        raise PermissionDenied("Online ordering is unavailable.")
    return row


def relationship(actor, storefront):
    if (not history_enabled(actor) or storefront.business.primary_owner_id == actor.pk):
        return None
    return CustomerRelationship.objects.filter(
        profile__user_id=actor.pk, profile__user__is_active=True, profile__user__is_staff=False,
        profile__user__is_superuser=False, status=CustomerRelationship.Status.APPROVED,
        business_id=storefront.business_id, customer__business_entity_id=storefront.business_id,
        customer__is_active=True,
    ).select_related("customer").first()


def seller_settings(storefront):
    if not store_commerce.enabled() or not store_commerce.synchronized():
        return None
    if not discovery_policy.eligible(storefront):
        return None
    if not module_status(business_id=storefront.business_id, branch_id=storefront.branch_id,
                         key=COMMERCE).ready:
        return None
    return StorefrontOrdering.objects.filter(storefront=storefront, branch_id=storefront.branch_id,
        enabled=True).filter(models.Q(pickup=True) | models.Q(delivery=True)).first()


def ordering(actor, storefront):
    """Read-time projection; rechecked inside coordinated transactions on writes."""
    if not history_enabled(actor):
        return None, None
    settings_row = seller_settings(storefront)
    if not settings_row:
        return None, None
    if storefront.business.primary_owner_id == actor.pk:
        return None, None
    # A rejected/pending legacy link is not a retail purchase restriction.
    # Preserve explicit suspensions and inactive previously approved customers.
    if CustomerRelationship.objects.filter(business_id=storefront.business_id, profile__user=actor).filter(
        models.Q(status="suspended") | models.Q(status="approved", customer__is_active=False)
    ).exists():
        return None, None
    return settings_row, relationship(actor, storefront)


def require_ordering(actor, storefront):
    settings_row, connection = ordering(actor, storefront)
    if not settings_row:
        raise PermissionDenied("Online ordering is unavailable for this buyer or storefront.")
    return settings_row, connection
