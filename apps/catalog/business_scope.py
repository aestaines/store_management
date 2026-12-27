"""Catalog boundaries shared by business-scoped readers and transaction inputs."""
from django.db.models import F, Q

from .models import Product


def business_products(business_id):
    """Allow legacy unassigned definitions, never another business's definitions."""
    rows = Product.objects.filter(business_entity_id=business_id).filter(
        Q(subcategory__isnull=True) | Q(subcategory__category_id=F("category_id"))
    )
    for relation in ("category", "brand", "base_unit", "purchase_unit", "selling_unit"):
        field = relation + "__business_entity_id"
        rows = rows.filter(Q(**{field: business_id}) | Q(**{field + "__isnull": True}))
    return rows


def business_variants(rows, business_id):
    if business_id is None:
        return rows.filter(product__business_entity__isnull=True)
    return rows.filter(business_key=business_id, product__in=business_products(business_id))
