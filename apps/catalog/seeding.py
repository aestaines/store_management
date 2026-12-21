"""Idempotent seeders shared by the management commands. Running them again never creates duplicates."""
import datetime as dt
import random
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Q

from .models import (Brand, Category, Product, ProductBarcode, ProductVariant, Subcategory, UnitConversion,
                     UnitOfMeasurement)
from .seed_data.products import PRODUCTS
from .seed_data.taxonomy import BRANDS, CATEGORIES, GENERAL_CONVERSIONS, UNITS

EXEMPT_CATEGORIES = {"Rice & Grains", "Fruits & Vegetables"}
EXEMPT_SUBCATEGORIES = {"Chicken Eggs", "Chicken", "Pork", "Beef", "Frozen Fish"}
CASE_OF_24 = {"Soft Drinks", "Bottled Water", "Mineral Water", "Sardines", "Corned Beef", "Tuna", "Luncheon Meat",
              "Meatloaf", "Pork and Beans", "Condensed Milk", "Evaporated Milk"}
BOX_OF_24 = {"Instant Noodles", "Pancit Canton", "Cup Noodles"}


def seed_units():
    created = 0
    for name, abbr, decimals in UNITS:
        _, new = UnitOfMeasurement.objects.get_or_create(abbreviation=abbr, defaults={"name": name, "allow_decimal": decimals})
        created += new
    for a, b, factor in GENERAL_CONVERSIONS:
        src, dst = UnitOfMeasurement.objects.get(abbreviation=a), UnitOfMeasurement.objects.get(abbreviation=b)
        if not UnitConversion.objects.filter(product__isnull=True).filter(
                Q(from_unit=src, to_unit=dst) | Q(from_unit=dst, to_unit=src)).exists():
            UnitConversion.objects.create(from_unit=src, to_unit=dst, factor=factor)
    return created


def seed_categories():
    created = 0
    for name, code, subs in CATEGORIES:
        cat = Category.objects.filter(Q(name=name) | Q(code=code)).first()
        if cat is None:
            cat = Category.objects.create(name=name, code=code)
            created += 1
        for sub in subs:
            Subcategory.objects.get_or_create(category=cat, name=sub)
    return created


def seed_subcategories():
    seed_categories()  # subcategories need their categories
    return Subcategory.objects.count()


def seed_brands():
    return sum(Brand.objects.get_or_create(name=b)[1] for b in BRANDS)


def _barcode_for(n):
    from .ean import check_digit

    base = f"200{900000000 + n:09d}"
    return base + check_digit(base)


def _unit(abbr):
    return UnitOfMeasurement.objects.get(abbreviation=abbr)


def _purchase_rule(category, sub, unit):
    """(purchase unit abbreviation, base units per purchase unit or None for a general rule)."""
    if category == "Rice & Grains" and unit == "kg":
        return "sack", 25
    if sub in CASE_OF_24:
        return "case", 24
    if sub in BOX_OF_24 and unit == "pcs":
        return "box", 24
    if sub == "Chicken Eggs" and unit == "pcs":
        return "doz", None
    return None, None


@transaction.atomic
def seed_products(today=None):
    """Create the sample catalogue plus opening stock. Existing SKUs are left untouched."""
    from apps.inventory import services as stock
    from apps.inventory.models import StockMovement
    from apps.stores.models import Store, Warehouse

    seed_units()
    seed_categories()
    store = Store.objects.filter(is_active=True, business_entity__isnull=True).order_by("-is_default", "id").first()
    if store is None and Store.objects.exists():
        from django.core.management.base import CommandError
        raise CommandError("Legacy sample products require an unassigned demo store.")
    if store is None:
        store = Store.objects.create(name="My Store", code="MAIN", is_default=True)
    warehouse = (store.warehouses.filter(is_active=True, is_default=True).first() or store.warehouses.filter(is_active=True).first())
    if warehouse is None:
        warehouse = Warehouse.objects.create(store=store, name="Sales Floor", code=f"{store.code}-FLOOR", is_default=True)

    today = today or dt.date.today()
    rng = random.Random(2024)
    created = 0
    per_category = {}
    for n, (cat_name, sub_name, brand_name, name, unit_abbr, price, expiry) in enumerate(PRODUCTS, start=1):
        category = Category.objects.get(name=cat_name)
        index = per_category[cat_name] = per_category.get(cat_name, 0) + 1
        sku = f"{category.code}-{index:04d}"
        if ProductVariant.objects.filter(sku=sku, business_key=0).exists():
            continue
        subcategory = Subcategory.objects.get(category=category, name=sub_name)
        brand = Brand.objects.get_or_create(name=brand_name)[0] if brand_name else None
        base = _unit(unit_abbr)
        purchase_abbr, per_purchase = _purchase_rule(cat_name, sub_name, unit_abbr)
        purchase = _unit(purchase_abbr) if purchase_abbr else None
        exempt = cat_name in EXEMPT_CATEGORIES or sub_name in EXEMPT_SUBCATEGORIES
        product = Product.objects.create(
            name=name, category=category, subcategory=subcategory, brand=brand, base_unit=base, purchase_unit=purchase,
            tax_type=Product.TaxType.EXEMPT if exempt else Product.TaxType.VAT,
            reorder_level=20 if base.allow_decimal else 12, min_stock_level=5, track_expiry=expiry)
        if purchase and per_purchase:
            UnitConversion.objects.create(from_unit=purchase, to_unit=base, factor=per_purchase, product=product)
        price = Decimal(price)
        variant = ProductVariant.objects.create(
            product=product, name="Standard", is_default=True, sku=sku, selling_price=price,
            cost_price=(price * Decimal("0.80")).quantize(Decimal("0.0001")),
            wholesale_price=0 if expiry else (price * Decimal("0.94")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        ProductBarcode.objects.create(variant=variant, code=_barcode_for(n), is_primary=True)
        created += 1

        if StockMovement.objects.filter(variant=variant).exists():
            continue
        if n % 29 == 0:
            continue  # leave a few items out of stock so the alerts have something to show
        qty = Decimal(rng.randint(2, 9) if n % 17 == 0 else rng.randint(25, 140))
        if expiry:
            batches = [("B1", today + dt.timedelta(days=rng.randint(10, 90)), qty)]
            if n % 5 == 0:
                batches.append(("B0", today + dt.timedelta(days=rng.randint(2, 9)), Decimal(rng.randint(3, 10))))
            for number, exp_date, q in batches:
                batch = stock.get_or_create_batch(variant, f"{number}-{today:%y%m}", exp_date)
                stock.post_movement(warehouse=warehouse, variant=variant, quantity=q, movement_type=StockMovement.Type.OPENING,
                                    batch=batch, unit_cost=variant.cost_price, note="Sample opening stock")
        else:
            stock.post_movement(warehouse=warehouse, variant=variant, quantity=qty, movement_type=StockMovement.Type.OPENING,
                                unit_cost=variant.cost_price, note="Sample opening stock")
    return created
