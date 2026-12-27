"""Read-only planning and transactional application of a minimart sample set."""
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.core.management.base import CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.customers.models import Customer
from apps.inventory import services as stock
from apps.inventory.models import StockMovement
from apps.stores.models import BusinessEntity, Store, Warehouse
from apps.suppliers.models import Supplier

from .ean import check_digit
from .models import Brand, Category, Product, ProductBarcode, ProductVariant, Subcategory, UnitConversion, UnitOfMeasurement
from .seed_data.products import PRODUCTS
from .seed_data.taxonomy import BRANDS, CATEGORIES, UNITS
from .seeding import EXEMPT_CATEGORIES, EXEMPT_SUBCATEGORIES, _purchase_rule


MARK = "AESBizNiz minimart sample v1"
SUPPLIERS = ("Demo Harvest Foods", "Demo Pantry Wholesale", "Demo Island Drinks", "Demo Home Essentials")
CUSTOMERS = ("Demo Ana", "Demo Ben", "Demo Carla", "Demo Diego", "Demo Elena")


def _one(rows, label, lock):
    if lock:
        rows = rows.select_for_update()
    matches = list(rows.order_by("pk")[:2])
    if len(matches) != 1:
        raise CommandError(f"Expected exactly one {label}. Check the target and specify its code.")
    if not matches[0].is_active:
        raise CommandError(f"The selected {label} is inactive.")
    return matches[0]


def target(options, lock=False):
    code = options["business_code"]
    name = (options["business_name"] or "").strip()
    if not code and not name:
        raise CommandError("Provide a nonempty business name or code.")
    match = Q(code__iexact=code) if code else Q(registered_name__iexact=name) | Q(business_name__iexact=name)
    business = _one(BusinessEntity.objects.filter(match), "business", lock)
    stores = Store.objects.filter(business_entity=business)
    if options["store_code"]:
        stores = stores.filter(code__iexact=options["store_code"])
    else:
        stores = stores.filter(is_active=True)
    branch = _one(stores, "store", lock)
    locations = Warehouse.objects.filter(store=branch)
    if options["warehouse_code"]:
        locations = locations.filter(code__iexact=options["warehouse_code"])
    else:
        locations = locations.filter(is_active=True, is_default=True)
    return business, branch, _one(locations, "warehouse", lock)


@dataclass(frozen=True)
class Item:
    sku: str
    barcode: str
    quantity: int
    row: tuple


def samples(limit):
    for n, row in enumerate(PRODUCTS[:limit], 1):
        prefix = f"209{n:09d}"
        yield Item(f"DEMO-{n:04d}", prefix + check_digit(prefix), 4 if n % 17 == 0 else 24, row)


def references(items, business, *, full=False):
    # Reference keys use the source taxonomy, while demo labels have a separate namespace.
    units = {abbr: (name, decimal) for name, abbr, decimal in UNITS}
    categories = {name: code for name, code, _ in CATEGORIES}
    specs = {}
    for item in (() if full else items):
        category, sub, brand, _, unit, _, _ = item.row
        purchase, _ = _purchase_rule(category, sub, unit)
        for abbr in (unit, purchase):
            if abbr:
                name, decimal = units[abbr]
                specs["unit", abbr] = (UnitOfMeasurement, dict(abbreviation=abbr, name=name, allow_decimal=decimal))
        specs["category", category] = (Category, dict(name=category, code=categories[category]))
        specs["sub", category, sub] = (Subcategory, dict(name=sub, category__name=category))
        if brand:
            specs["brand", brand] = (Brand, dict(name=brand))

    if full:
        specs = {}
        for name, abbr, decimal in UNITS:
            specs["unit", abbr] = (UnitOfMeasurement, dict(
                name="Demo " + name, abbreviation="sm" + abbr, allow_decimal=decimal))
        for name, code, children in CATEGORIES:
            specs["category", name] = (Category, dict(name="Demo " + name, code="SM" + code))
            for child in children:
                specs["sub", name, child] = (Subcategory, dict(name=child, category__name="Demo " + name))
        for name in sorted(set(BRANDS) | {r[2] for r in PRODUCTS if r[2]}):
            specs["brand", name] = (Brand, dict(name="Demo " + name))

    existing = {}
    for model in (UnitOfMeasurement, Category, Subcategory, Brand):
        if model is Subcategory:
            rows = model.objects.filter(category__business_entity=business).select_related("category")
        else:
            rows = model.objects.filter(business_entity=business)
        for obj in rows:
            if model is Subcategory:
                keys = [("sub", obj.category.name, obj.name)]
            elif model is UnitOfMeasurement:
                keys = [("unit", obj.abbreviation), ("unit_name", obj.name)]
            elif model is Category:
                keys = [("category", obj.name), ("code", obj.code)]
            else:
                keys = [("brand", obj.name)]
            for key in keys:
                existing[tuple(s.casefold() for s in key)] = obj

    refs, missing = {}, {}
    for key, (model, fields) in specs.items():
        if model is Subcategory:
            lookup = ("sub", fields["category__name"], fields["name"])
        else:
            lookup = (key[0], fields.get("abbreviation", fields["name"]))
        obj = existing.get(tuple(s.casefold() for s in lookup))
        if model is Category:
            obj = obj or existing.get(("code", fields["code"].casefold()))
        if model is UnitOfMeasurement:
            obj = obj or existing.get(("unit_name", fields["name"].casefold()))
        if obj is None:
            missing[key] = (model, fields)
        elif not obj.is_active or any(getattr(obj, k) != value for k, value in fields.items() if "__" not in k):
            raise CommandError(f"Inactive or conflicting business reference {key}. No changes made.")
        else:
            refs[key] = obj
    return refs, missing


def plan(business, warehouse, limit, *, store_items=None):
    items = list(samples(limit) if store_items is None else store_items)
    skus = [i.sku for i in items]
    codes = [i.barcode for i in items]
    variants = ProductVariant.objects.filter(product__business_entity=business)
    existing = {v.sku: v for v in variants.filter(sku__in=skus).select_related("product")}
    barcodes = dict(ProductBarcode.objects.filter(
        variant__product__business_entity=business, code__in=codes,
    ).values_list("code", "variant_id"))
    if variants.filter(sku__in=codes).exists() or ProductBarcode.objects.filter(
        variant__product__business_entity=business, code__in=skus
    ).exists():
        raise CommandError("A planned identifier conflicts with another scan code.")
    if set(existing).difference(skus):
        raise CommandError("Conflicting SKU casing.")
    if Product.objects.filter(business_entity=business, name__in=[i.row[3] for i in items]).exclude(
        pk__in=[v.product_id for v in existing.values()]
    ).exists():
        raise CommandError("An existing product uses a planned sample name.")
    pending = []
    for item in items:
        old = existing.get(item.sku)
        if old is None and item.barcode not in barcodes:
            pending.append(item)
        elif not (old and old.product.description == MARK and old.product.name == item.row[3]
                  and old.is_default and barcodes.get(item.barcode) == old.pk):
            raise CommandError(f"Identifier collision for {item.sku}. Existing records are never overwritten.")
    # A previous run belongs to its original warehouse. Never replenish a sold item.
    previous = StockMovement.objects.filter(warehouse=warehouse, reference_type="demo_minimart",
                                            movement_type=StockMovement.Type.OPENING, variant_id__in=[v.pk for v in existing.values()]).values("variant_id").distinct().order_by()
    if previous.count() != len(existing):
        raise CommandError("Existing sample products lack matching opening entries at this location.")
    refs, missing = references(pending, business, full=store_items is not None)
    contacts = []
    for model, names in ((Supplier, SUPPLIERS), (Customer, CUSTOMERS)):
        for name in names:
            matches = list(model.objects.filter(business_entity=business, name__iexact=name)[:2])
            if not matches:
                contacts.append((model, name))
            elif len(matches) != 1 or matches[0].notes != MARK:
                raise CommandError(f"Existing {model.__name__} conflicts with {name}.")
    return pending, refs, missing, contacts


def apply_plan(business, warehouse, pending, refs, missing, contacts):
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("The seed must run in a transaction.")
    for key, (model, fields) in missing.items():
        if model is Subcategory:
            fields = dict(name=key[2], category=refs["category", key[1]])
        else:
            fields = dict(fields, business_entity=business)
        refs[key] = model.objects.create(**fields)
    for model, name in contacts:
        model.objects.create(name=name, business_entity=business, notes=MARK)
    today = timezone.localdate()
    for item in pending:
        category, sub, brand, name, abbr, price, expiry = item.row
        base = refs["unit", abbr]
        purchase, factor = _purchase_rule(category, sub, abbr)
        exempt = category in EXEMPT_CATEGORIES or sub in EXEMPT_SUBCATEGORIES
        product = Product.objects.create(
            business_entity=business, name=name, description=MARK, base_unit=base, track_expiry=expiry,
            category=refs["category", category], subcategory=refs["sub", category, sub],
            brand=refs.get(("brand", brand)), purchase_unit=refs.get(("unit", purchase)),
            tax_type=Product.TaxType.EXEMPT if exempt else Product.TaxType.VAT, reorder_level=10,
        )
        if purchase:
            UnitConversion.objects.create(product=product, from_unit=product.purchase_unit,
                                          to_unit=base, factor=factor or 12)
        price = Decimal(str(price))
        variant = ProductVariant.objects.create(
            product=product, sku=item.sku, is_default=True, selling_price=price,
            cost_price=price * Decimal("0.80"),
            wholesale_price=(price * Decimal("0.94")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        )
        ProductBarcode.objects.create(variant=variant, code=item.barcode, is_primary=True)
        batch = None
        if expiry:
            days = 5 if item.quantity == 4 else 45
            batch = stock.get_or_create_batch(variant, "DEMO-01", today + timedelta(days=days))
        stock.post_movement(warehouse=warehouse, variant=variant, quantity=item.quantity, batch=batch,
                            unit_cost=variant.cost_price, movement_type=StockMovement.Type.OPENING,
                            reference_type="demo_minimart", reference_id=product.pk, note=MARK)
