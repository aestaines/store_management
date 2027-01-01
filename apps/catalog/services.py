from collections import deque
from decimal import Decimal

from django.db.models import Q

from . import ean
from .business_scope import business_variants
from .models import Product, ProductBarcode, ProductVariant, UnitConversion


class ConversionError(ValueError):
    """Raised when two units cannot be converted for a product."""


# ------------------------------------------------------------------ unit conversion
def _edges(product=None):
    """Adjacency map {unit_id: {neighbour_id: factor}}. Product-specific rules override global ones."""
    graph = {}

    def add(conv):
        graph.setdefault(conv.from_unit_id, {})[conv.to_unit_id] = Decimal(conv.factor)
        graph.setdefault(conv.to_unit_id, {})[conv.from_unit_id] = Decimal(1) / Decimal(conv.factor)

    for conv in UnitConversion.objects.filter(product__isnull=True):
        add(conv)
    if product is not None:
        for conv in UnitConversion.objects.filter(product=product):
            add(conv)
    return graph


def conversion_factor(from_unit, to_unit, product=None):
    """How many `to_unit` make 1 `from_unit`. Raises ConversionError when they are not related."""
    if from_unit.pk == to_unit.pk:
        return Decimal(1)
    graph = _edges(product)
    seen = {from_unit.pk}
    queue = deque([(from_unit.pk, Decimal(1))])
    while queue:
        unit_id, factor = queue.popleft()
        for neighbour, step in graph.get(unit_id, {}).items():
            if neighbour == to_unit.pk:
                return factor * step
            if neighbour not in seen:
                seen.add(neighbour)
                queue.append((neighbour, factor * step))
    scope = f" for {product.name}" if product is not None else ""
    raise ConversionError(f"No conversion from {from_unit.abbreviation} to {to_unit.abbreviation}{scope}. "
                          f"Add one under Catalog > Units.")


def convert_quantity(quantity, from_unit, to_unit, product=None):
    return Decimal(quantity) * conversion_factor(from_unit, to_unit, product)


def to_base_quantity(product, quantity, unit=None):
    """Quantity in the product's base unit. `unit` defaults to the base unit itself."""
    return convert_quantity(quantity, unit or product.base_unit, product.base_unit, product)


def missing_conversions(product):
    """Units of a product that cannot be converted to its base unit yet (for friendly warnings)."""
    problems = []
    for unit in (product.purchase_unit, product.selling_unit):
        if unit and unit.pk != product.base_unit_id:
            try:
                conversion_factor(unit, product.base_unit, product)
            except ConversionError:
                problems.append(unit)
    return problems


# ------------------------------------------------------------------ SKU and barcodes
def generate_sku(category=None, *, business_entity_id=None):
    prefix = (category.code if category is not None and category.code else "PRD").upper()
    variants = ProductVariant.objects.filter(business_key=business_entity_id or 0)
    n = variants.count() + 1
    while True:
        sku = f"{prefix}-{n:05d}"
        if not variants.filter(sku=sku).exists() and not ProductBarcode.objects.filter(
                business_key=business_entity_id or 0, code__iexact=sku).exists():
            return sku
        n += 1


def generate_internal_barcode(*, business_entity_id=None):
    """Next free EAN-13 in the '200' range reserved for in-store use."""
    codes = ProductBarcode.objects.filter(business_key=business_entity_id or 0)
    n = codes.filter(code__startswith="200").count() + 1
    while True:
        base = f"200{n:09d}"
        code = base + ean.check_digit(base)
        if not codes.filter(code=code).exists() and not ProductVariant.objects.filter(
                business_key=business_entity_id or 0, sku=code).exists():
            return code
        n += 1


def set_primary_barcode(variant, code):
    """Make `code` the variant's primary barcode (or remove the primary when blank)."""
    code = (code or "").strip()
    current = variant.barcodes.filter(is_primary=True).first()
    if not code:
        if current:
            current.delete()
        return None
    if current and current.code == code:
        return current
    existing = variant.barcodes.filter(code=code).first()
    variant.barcodes.filter(is_primary=True).update(is_primary=False)
    if existing:
        existing.is_primary = True
        existing.save(update_fields=["is_primary", "updated_at"])
        return existing
    if current:
        current.code = code
        current.is_primary = True
        current.save(update_fields=["code", "is_primary", "updated_at"])
        return current
    return ProductBarcode.objects.create(variant=variant, code=code, is_primary=True)


def find_variant_by_code(code, *, active_only=True, business_entity=None):
    """Match barcode before SKU. A missing business selects unassigned products only."""
    code = (code or "").strip()
    if not code:
        return None
    qs = ProductVariant.objects.select_related("product", "product__base_unit", "product__selling_unit",
                                               "product__purchase_unit")
    if active_only:
        qs = qs.filter(is_active=True, product__is_active=True)
    business_id = getattr(business_entity, "pk", business_entity)
    qs = business_variants(qs, business_id)
    barcodes = ProductBarcode.objects.filter(code=code, business_key=business_id or 0,
                                            variant__product__business_entity_id=business_id)
    barcode = barcodes.first()
    if barcode:
        return qs.filter(pk=barcode.variant_id).first()
    return qs.filter(sku__iexact=code).first()


def search_variants(text, *, field="all", limit=10, active_only=True, warehouse=None, business_entity=None, products=None, pos_menu=False):
    """Search an authorized product queryset or one business, defaulting to unassigned."""
    text = (text or "").strip()
    qs = ProductVariant.objects.select_related(
        "product", "product__base_unit", "product__selling_unit", "product__purchase_unit",
        "product__brand", "product__category",
    ).prefetch_related("barcodes")
    if active_only:
        qs = qs.filter(is_active=True, product__is_active=True)
    if products is None or business_entity is not None:
        qs = business_variants(qs, getattr(business_entity, "pk", business_entity))
    if products is not None:
        qs = qs.filter(product__in=products)
    if warehouse is not None:
        condition = Q(stock_levels__warehouse=warehouse)
        if pos_menu:
            condition |= Q(product__made_to_order=True)
        qs = qs.filter(condition).distinct()
    if len(text) < 2:
        return qs.none()

    barcode_variants = ProductBarcode.objects.filter(code__icontains=text).values("variant_id")
    filters = {
        "all": (
            Q(product__name__icontains=text) | Q(name__icontains=text) | Q(sku__icontains=text)
            | Q(pk__in=barcode_variants) | Q(product__brand__name__icontains=text)
            | Q(product__category__name__icontains=text)
        ),
        "sku": Q(sku__icontains=text),
        "name": Q(product__name__icontains=text) | Q(name__icontains=text),
        "barcode": Q(pk__in=barcode_variants),
        "brand": Q(product__brand__name__icontains=text),
        "category": Q(product__category__name__icontains=text),
    }
    query = filters.get(field, filters["all"])
    return qs.filter(query).order_by("product__name", "name")[:limit]
