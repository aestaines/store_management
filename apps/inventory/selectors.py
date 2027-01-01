"""Read-only stock queries."""
import datetime as dt
from decimal import Decimal

from django.db.models import (Case, DecimalField, ExpressionWrapper, F, OuterRef, Q, Subquery, Sum, Value, When)
from django.db.models.functions import Coalesce

from apps.core.scope import scope_store
from apps.stores.models import Warehouse

from .models import StockLevel, StockMovement

QTY = DecimalField(max_digits=14, decimal_places=3)
ZERO = Value(Decimal("0"), output_field=QTY)


def matching_stock(warehouse="warehouse"):
    """Match product ownership to the location, including legacy unassigned pairs."""
    business = warehouse + "__store__business_entity_id"
    return (
        Q(variant__product__business_entity_id=F(business), variant__product__business_entity__isnull=False,
          **{business + "__isnull": False}) |
        Q(variant__product__business_entity__isnull=True, **{business + "__isnull": True})
    ) & (Q(batch__isnull=True) | Q(batch__variant_id=F("variant_id")))


def product_stock_total(*, business_entity_id=...):
    """Annotation: total stock of a product (all variants, warehouses, batches) in its base unit."""
    levels = StockLevel.objects.filter(variant__product=OuterRef("pk"))
    if business_entity_id is not ...:
        levels = levels.filter(warehouse__store__business_entity_id=business_entity_id)
    sub = (levels.order_by()
           .values("variant__product").annotate(total=Sum("quantity")).values("total")[:1])
    return Coalesce(Subquery(sub, output_field=QTY), ZERO, output_field=QTY)


def variant_stock_total(warehouse_id=None, store_id=None, *, warehouses=None, packed=False):
    levels = StockLevel.objects.filter(matching_stock(), variant=OuterRef("pk"))
    if warehouses is not None:
        levels = levels.filter(warehouse__in=warehouses)
    if warehouse_id:
        levels = levels.filter(warehouse_id=warehouse_id)
    elif store_id: #Added
        levels = levels.filter(warehouse__store_id=store_id)
        
    sub = (
        levels.order_by()
        .values("variant")
        .annotate(total=Sum("packed" if packed else "quantity"))
        .values("total")[:1]
    )
    return Coalesce(Subquery(sub, output_field=QTY), ZERO, output_field=QTY)


def allowed_warehouses(user):
    return scope_store(Warehouse.objects.filter(is_active=True).select_related("store"), user, "store")


def product_stock_rows(product):
    return (StockLevel.objects.filter(variant__product=product, warehouse__store__business_entity_id=product.business_entity_id).exclude(quantity=0)
            .select_related("warehouse", "warehouse__store", "variant", "batch").order_by("variant__name", "warehouse__name"))


def recent_movements(product, limit=10):
    return (StockMovement.objects.filter(variant__product=product, warehouse__store__business_entity_id=product.business_entity_id)
            .select_related("warehouse", "variant", "created_by")[:limit])


def stock_status_counts():
    from apps.catalog.models import Product

    qs = Product.objects.filter(is_active=True).annotate(total=product_stock_total())
    return {
        "out": qs.filter(total__lte=0).count(),
        "low": qs.filter(total__gt=0, total__lte=F("reorder_level")).count(),
    }


def inventory_valuation(store_id=None, warehouse_id=None, *, warehouses=None):
    levels = StockLevel.objects.filter(matching_stock(), quantity__gt=0)
    if warehouses is not None:
        levels = levels.filter(warehouse__in=warehouses)
    if warehouse_id:
        levels = levels.filter(warehouse_id=warehouse_id)
    elif store_id:
        levels = levels.filter(warehouse__store_id=store_id)
    value = levels.aggregate(v=Sum(ExpressionWrapper(
        F("quantity") * F("variant__cost_price"), output_field=DecimalField(max_digits=26, decimal_places=7))))["v"]
    return (value or Decimal("0")).quantize(Decimal("0.01"))


# def expiring_levels(days=30, store_id=None, warehouse_id=None, include_expired=True):
#     today = dt.date.today()
#     qs = (StockLevel.objects.filter(quantity__gt=0, batch__isnull=False, batch__expiry_date__isnull=False,
#                                     batch__expiry_date__lte=today + dt.timedelta(days=days))
#           .select_related("variant", "variant__product", "variant__product__base_unit", "warehouse", "batch"))
#     if not include_expired:
#         qs = qs.filter(batch__expiry_date__gte=today)        
#     if warehouse_id:
#         qs = qs.filter(warehouse_id=warehouse_id)
#     elif store_id:
#         qs = qs.filter(warehouse__store_id=store_id)
#     return qs.order_by("batch__expiry_date")


def expiring_levels(days=30, store_id=None, warehouse_id=None, include_expired=True, *, today=None):
    today = today or dt.date.today()

    qs = (
        StockLevel.objects.filter(
            matching_stock(), quantity__gt=0,
            batch__isnull=False,
            batch__expiry_date__isnull=False,
            batch__expiry_date__lte=today + dt.timedelta(days=days),
        )
        .select_related(
            "variant",
            "variant__product",
            "variant__product__base_unit",
            "warehouse",
            "warehouse__store",
            "batch",
        )
    )

    if not include_expired:
        qs = qs.filter(batch__expiry_date__gte=today)

    # A selected warehouse takes priority over the store filter.
    if warehouse_id:
        qs = qs.filter(warehouse_id=warehouse_id)
    elif store_id:
        qs = qs.filter(warehouse__store_id=store_id)

    return qs.order_by("batch__expiry_date", "variant__product__name")
