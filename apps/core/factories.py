"""Small helpers that build test data through the ORM."""
import itertools
from decimal import Decimal

from apps.catalog.models import Category, Product, ProductVariant, Subcategory, UnitConversion, UnitOfMeasurement
from apps.inventory import services as stock
from apps.inventory.models import StockMovement
from apps.stores.models import Store, Warehouse

_counter = itertools.count(1)


def make_store(code="MAIN", **kwargs):
    store = Store.objects.create(name=kwargs.pop("name", f"Store {code}"), code=code, is_default=kwargs.pop("is_default", True), **kwargs)
    warehouse = Warehouse.objects.create(store=store, name="Floor", code=f"{code}-F", is_default=True)
    return store, warehouse


def make_unit(abbr="pcs", name=None, decimal=False):
    unit, _ = UnitOfMeasurement.objects.get_or_create(abbreviation=abbr, defaults={"name": name or abbr.title(), "allow_decimal": decimal})
    return unit


def make_category(name="General", code="GEN"):
    return Category.objects.get_or_create(name=name, defaults={"code": code})[0]


def make_product(name=None, *, price="100.00", cost="60.00", base="pcs", decimal=False, tax="vat", expiry=False,
                 batches=False, purchase_unit=None, selling_unit=None, wholesale="0", category=None, reorder=5, business_entity=None):
    n = next(_counter)
    base_unit = make_unit(base, decimal=decimal)
    product = Product.objects.create(
        business_entity=business_entity, name=name or f"Item {n}", category=category or make_category(), base_unit=base_unit,
        purchase_unit=purchase_unit, selling_unit=selling_unit, tax_type=tax, track_expiry=expiry,
        track_batches=batches or expiry, reorder_level=reorder)
    return ProductVariant.objects.create(product=product, name="Standard", is_default=True, sku=f"SKU-{n:05d}",
                                         selling_price=Decimal(price), cost_price=Decimal(cost), wholesale_price=Decimal(wholesale))


def stock_in(variant, warehouse, qty, *, batch_number=None, expiry=None):
    batch = stock.get_or_create_batch(variant, batch_number, expiry) if batch_number else None
    return stock.post_movement(warehouse=warehouse, variant=variant, quantity=Decimal(str(qty)),
                               movement_type=StockMovement.Type.OPENING, batch=batch, unit_cost=variant.cost_price)


def on_hand(variant, warehouse=None):
    return stock.on_hand(variant, warehouse)
