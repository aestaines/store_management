"""Separate buyer-facing projections, never return raw ERP catalog data."""
from decimal import Decimal

from django.conf import settings
from django.db.models import F, Q
from django.urls import reverse

from apps.catalog.business_scope import business_variants
from apps.catalog.models import ProductVariant
from apps.catalog.menu import configurable_variants
from apps.catalog.secure_products import products_visible, _synchronized, LIST
from apps.core.action_registry import CATALOG, CUSTOMERS
from apps.core.entitlements import module_status, subscription_snapshot
from . import portal_policy
from .models import CustomerCatalogListing, CustomerStorefront, CustomerRelationship

TRADE = ("reseller", "business", "distributor")


def enabled():
    from apps.catalog.secure_products import enabled as catalog_enabled
    return bool(settings.ERP_CUSTOMER_DISCOVERY_ENABLED and portal_policy.enabled()
                and catalog_enabled() and _synchronized(LIST))


def owner_allowed(actor, scope):
    return bool(enabled() and portal_policy.owner_allowed(actor, scope)
                and products_visible(actor, scope))


def storefront_rows():
    return CustomerStorefront.objects.filter(
        published=True, business__is_active=True, business__primary_owner__is_active=True,
        branch__is_active=True, branch__business_entity_id=F("business_id"),
    ).select_related("business", "branch", "business__primary_owner")


def eligible(row):
    if (not enabled() or not row.published or not row.business.is_active
            or not row.branch.is_active or row.branch.business_entity_id != row.business_id
            or not row.business.primary_owner_id or not row.business.primary_owner.is_active):
        return False
    from apps.core import store_customers
    if not store_customers.enabled() or not store_customers.synchronized():
        return False
    snapshot = subscription_snapshot(row.business_id)
    return all(module_status(business_id=row.business_id, branch_id=row.branch_id,
                             key=key, snapshot=snapshot).ready for key in (CATALOG, CUSTOMERS))


def visible_storefronts(rows):
    # Local authenticated pilot: evaluate live subscription and deployment for each search result.
    # Scope counts and pagination after eligibility; never reveal suspended/unpublished businesses.
    return [row for row in rows if eligible(row)]


def requests_open(row):
    from .models import CustomerConnectionSettings
    return bool(row.accept_requests and CustomerConnectionSettings.objects.filter(
        business_id=row.business_id, accepting=True).exists())


def variants(business_id):
    return configurable_variants(business_variants(ProductVariant.objects.filter(
        is_active=True, product__is_active=True, product__category__is_active=True,
        product__base_unit__is_active=True,
    ), business_id)).filter(
        Q(product__selling_unit__isnull=True) | Q(product__selling_unit__is_active=True)
    ).select_related("product__base_unit", "product__selling_unit")


def listings(row):
    return CustomerCatalogListing.objects.filter(
        storefront=row, published=True, variant__in=variants(row.business_id),
    ).select_related("variant__product__base_unit", "variant__product__selling_unit", "variant__product__category")


def approved_trade(actor, row):
    # Classification authorizes display, not credit, stock, wholesale orders or staff access.
    return CustomerRelationship.objects.filter(
        business_id=row.business_id, profile__user=actor, status="approved",
        customer__business_entity_id=row.business_id, customer__is_active=True,
        customer__credit_policy__classification__in=TRADE,
    ).exists()


def project(listing, trade):
    variant = listing.variant
    mode = listing.price_mode
    groups = variant.product.menu_groups if variant.product.made_to_order else []
    # Lowest permitted configuration for the catalog card; quick view starts at base price.
    minimum_extra = sum((min(Decimal(choice["price"]) for choice in group["choices"])
                         for group in groups if group["mode"] == "one"), Decimal("0"))
    return {
        "id": listing.pk,
        "name": variant.display_name,
        "variant_name": variant.name,
        "size": "" if groups else variant.size,
        "color": "" if groups else variant.color,
        "category_id": variant.product.category_id,
        "category": variant.product.category.name,
        "image_url": reverse("customer_portal:catalog_image", args=[listing.storefront_id, listing.pk])
            if variant.image or variant.product.image else "",
        "has_video": bool(variant.product.marketing_video_key),
        "has_menu_options": bool(groups),
        "minimum_menu_extra": minimum_extra,
        "unit": variant.product.unit_for_sale.abbreviation,
        "retail": variant.selling_price if mode in {"retail", "both"} else None,
        "trade": variant.wholesale_price if trade and mode in {"trade", "both"} and variant.wholesale_price > 0 else None,
    }


def storefront_card(row):
    """Prefer the explicit storefront image, otherwise a currently published catalog photo."""
    photo_id = None if row.branding_key else (listings(row).exclude(variant__image="", variant__product__image="")
                .order_by("pk").values_list("pk", flat=True).first())
    return {
        "name": row.display_name,
        "description": row.description,
        "url": reverse("customer_portal:catalog", args=[row.pk]),
        "image_url": reverse("customer_portal:branding_image", args=[row.pk]) if row.branding_key else (reverse("customer_portal:catalog_image", args=[row.pk, photo_id]) if photo_id else ""),
        "has_branding": bool(row.branding_key),
    }
