"""Bulk product import/export (CSV or Excel)."""
import csv
import io
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import transaction

from .models import Brand, Category, Product, ProductBarcode, ProductVariant, Subcategory, UnitOfMeasurement
from .services import generate_internal_barcode, generate_sku, set_primary_barcode

COLUMNS = ["sku", "barcode", "name", "description", "category", "subcategory", "brand", "base_unit",
           "purchase_unit", "selling_unit", "tax_type", "cost_price", "selling_price", "wholesale_price",
           "min_stock_level", "reorder_level", "track_expiry", "is_active"]
MAX_ROWS = 5000
TRUE_WORDS = {"1", "true", "yes", "y", "on"}


class _Rollback(Exception):
    pass


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    errors: list = field(default_factory=list)  # (row number, message)

    @property
    def ok(self):
        return not self.errors


def read_rows(uploaded):
    """Return a list of dicts keyed by lower-case column name."""
    name = uploaded.name.lower()
    if name.endswith(".xlsx"):
        from openpyxl import load_workbook

        wb = load_workbook(uploaded, read_only=True, data_only=True)
        sheet = wb.active
        rows = list(sheet.iter_rows(values_only=True))
        if not rows:
            return []
        header = [str(h or "").strip().lower() for h in rows[0]]
        return [{header[i]: ("" if v is None else v) for i, v in enumerate(r) if i < len(header)} for r in rows[1:]
                if any(v not in (None, "") for v in r)]
    text = uploaded.read().decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    return [{(k or "").strip().lower(): (v or "") for k, v in row.items()} for row in reader if any((v or "").strip() for v in row.values())]


def _text(row, key):
    return str(row.get(key, "") or "").strip()


def _decimal(row, key, default=None, errors=None, minimum=Decimal("0")):
    raw = _text(row, key)
    if raw == "":
        return default
    try:
        value = Decimal(raw.replace(",", ""))
    except InvalidOperation:
        errors.append(f"{key} must be a number")
        return default
    if value < minimum:
        errors.append(f"{key} cannot be negative")
        return default
    return value


def _unit(value):
    if not value:
        return None
    return (UnitOfMeasurement.objects.filter(abbreviation__iexact=value).first()
            or UnitOfMeasurement.objects.filter(name__iexact=value).first())


def import_products(uploaded, *, business_entity_id=None):
    rows = read_rows(uploaded)
    result = ImportResult()
    if len(rows) > MAX_ROWS:
        result.errors.append((0, f"Too many rows ({len(rows)}). The limit is {MAX_ROWS}."))
        return result
    if not rows:
        result.errors.append((0, "The file has no data rows."))
        return result
    try:
        with transaction.atomic():
            for number, row in enumerate(rows, start=2):
                errors = []
                created = _apply_row(row, errors, business_entity_id)
                if errors:
                    result.errors.append((number, "; ".join(errors)))
                elif created:
                    result.created += 1
                else:
                    result.updated += 1
            if result.errors:
                raise _Rollback
    except _Rollback:
        result.created = result.updated = 0
    return result


def _apply_row(row, errors, business_entity_id=None):
    name = _text(row, "name")
    if not name:
        errors.append("name is required")
    category = Category.objects.filter(name__iexact=_text(row, "category")).first()
    if not category:
        errors.append(f"unknown category '{_text(row, 'category')}'")
    sub = None
    if _text(row, "subcategory") and category:
        sub = Subcategory.objects.filter(category=category, name__iexact=_text(row, "subcategory")).first()
        if not sub:
            errors.append(f"unknown subcategory '{_text(row, 'subcategory')}' in {category.name}")
    base = _unit(_text(row, "base_unit"))
    if not base:
        errors.append(f"unknown base_unit '{_text(row, 'base_unit')}'")
    purchase = _unit(_text(row, "purchase_unit"))
    selling = _unit(_text(row, "selling_unit"))
    if _text(row, "purchase_unit") and not purchase:
        errors.append(f"unknown purchase_unit '{_text(row, 'purchase_unit')}'")
    if _text(row, "selling_unit") and not selling:
        errors.append(f"unknown selling_unit '{_text(row, 'selling_unit')}'")
    tax = (_text(row, "tax_type") or "vat").lower()
    if tax not in dict(Product.TaxType.choices):
        errors.append("tax_type must be vat, exempt or zero")
    cost = _decimal(row, "cost_price", Decimal("0"), errors)
    price = _decimal(row, "selling_price", None, errors)
    if price is None and not any("selling_price" in e for e in errors):
        errors.append("selling_price is required")
    wholesale = _decimal(row, "wholesale_price", Decimal("0"), errors)
    min_stock = _decimal(row, "min_stock_level", Decimal("0"), errors)
    reorder = _decimal(row, "reorder_level", Decimal("0"), errors)
    sku = _text(row, "sku").upper()
    barcode = _text(row, "barcode")

    variant = None
    if sku:
        variant = ProductVariant.objects.select_for_update().select_related("product").filter(
            sku=sku, is_default=True, product__business_entity_id=business_entity_id,
        ).first()
    if sku and not variant and ProductVariant.objects.filter(sku=sku, business_key=business_entity_id or 0).exists():
        errors.append(f"SKU {sku} is unavailable")
    if barcode:
        clash = ProductBarcode.objects.filter(code=barcode, business_key=business_entity_id or 0)
        if variant:
            clash = clash.exclude(variant=variant)
        if clash.exists():
            errors.append(f"barcode {barcode} is already used")
    if errors:
        return False

    brand = None
    if _text(row, "brand"):
        brand, _ = Brand.objects.get_or_create(name__iexact=_text(row, "brand"), defaults={"name": _text(row, "brand")})
    track_expiry = _text(row, "track_expiry").lower() in TRUE_WORDS
    active = _text(row, "is_active").lower() not in {"0", "false", "no", "n", "off"}

    values = dict(name=name, description=_text(row, "description"), category=category, subcategory=sub, brand=brand,
                  base_unit=base, purchase_unit=purchase, selling_unit=selling, tax_type=tax,
                  min_stock_level=min_stock, reorder_level=reorder, track_expiry=track_expiry, is_active=active)
    created = variant is None
    if created:
        product = Product(business_entity_id=business_entity_id, **values)
        product.save()
        variant = ProductVariant(product=product, name="Standard", is_default=True, sku=sku or generate_sku(category, business_entity_id=business_entity_id))
    else:
        product = variant.product
        from .replacement import status_blocker
        problem = status_blocker(product, active) if product.is_active != active else ""
        if problem:
            errors.append(problem)
            return False
        if not active:
            from apps.core.lifecycle import reason
            blocker = reason(product)
            if blocker:
                errors.append(blocker)
                return False
        for k, v in values.items():
            setattr(product, k, v)
        product.save()
    variant.selling_price = price
    variant.wholesale_price = wholesale
    variant.cost_price = cost
    variant.is_active = active
    variant.save()
    if barcode:
        set_primary_barcode(variant, barcode)
    elif created and not variant.barcodes.exists():
        set_primary_barcode(variant, generate_internal_barcode(business_entity_id=business_entity_id))
    return created


def export_rows(*, business_entity_id=None):
    """(headers, rows) for every product's default variant, ready for import again."""
    variants = (ProductVariant.objects.filter(is_default=True, product__business_entity_id=business_entity_id)
                .select_related("product", "product__category", "product__subcategory", "product__brand",
                                "product__base_unit", "product__purchase_unit", "product__selling_unit")
                .prefetch_related("barcodes").order_by("product__name"))
    rows = []
    for v in variants:
        p = v.product
        rows.append([
            v.sku, v.primary_barcode, p.name, p.description, p.category.name,
            p.subcategory.name if p.subcategory else "", p.brand.name if p.brand else "", p.base_unit.abbreviation,
            p.purchase_unit.abbreviation if p.purchase_unit else "", p.selling_unit.abbreviation if p.selling_unit else "",
            p.tax_type, v.cost_price, v.selling_price, v.wholesale_price, p.min_stock_level, p.reorder_level,
            "yes" if p.track_expiry else "no", "yes" if p.is_active else "no",
        ])
    return COLUMNS, rows
