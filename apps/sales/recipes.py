"""Plan the combined demand for a cart, including ingredients shared by several recipes."""
from collections import defaultdict
from decimal import Decimal

from apps.catalog.business_scope import business_variants
from apps.catalog.models import ProductVariant, RecipeIngredient
from apps.inventory import services as stock
from apps.inventory.models import StockMovement
from .models import IngredientUsage


def selected(product, selection):
    if not selection:
        return set()
    return {(group["name"], group["choices"][index]["name"])
            for group, indexes in zip(product.menu_groups, selection["picks"]) for index in indexes}


def plan_stock(lines, warehouse, store, exclude_hold=None):
    # The caller already holds the product locks and validated menu selections.
    products = {row["variant"].product_id for row in lines if row["variant"].product.made_to_order}
    recipes = defaultdict(list)
    for component in RecipeIngredient.objects.filter(product_id__in=products):
        recipes[component.product_id].append(component)
    amounts = defaultdict(Decimal)
    variants = {}
    ingredients = set()
    for row in lines:
        variant = row["variant"]
        product = variant.product
        row["ingredients"] = defaultdict(Decimal)
        if not product.made_to_order:
            amounts[variant.pk] += row["base_qty"]
            variants[variant.pk] = variant
            continue
        picks = selected(product, row.get("selection"))
        for component in recipes[product.pk]:
            if component.group and (component.group, component.choice) not in picks:
                continue
            key = component.variant_id
            ingredients.add(key)
            amount = component.quantity * row["quantity"]
            row["ingredients"][key] += amount
            amounts[key] += amount

    if ingredients:
        supply = business_variants(ProductVariant.objects.all(), store.business_entity_id).filter(
            pk__in=ingredients, is_active=True, product__is_active=True, product__made_to_order=False,
        ).select_related("product__base_unit").select_for_update().order_by("pk")
        variants.update({v.pk: v for v in supply})
        if not ingredients.issubset(variants):
            raise stock.StockError("A recipe ingredient is unavailable. Review the product recipe.")
        for row in lines:
            for key, amount in row["ingredients"].items():
                unit = variants[key].product.base_unit
                if amount != stock.q3(amount) or (not unit.allow_decimal and amount != amount.to_integral_value()):
                    raise stock.StockError(f"Check the recipe quantity for {variants[key].display_name} ({unit.abbreviation}).")

    for key in sorted(amounts):
        v = variants[key]
        if key not in ingredients and store.allow_negative_stock and not stock.has_quarantine(v, warehouse):
            continue
        available = stock.available_for_sale(v, warehouse, exclude_hold=exclude_hold)
        if available < amounts[key]:
            raise stock.InsufficientStock(v, available, amounts[key])
    return variants, amounts


def cost_per_base(row, variants):
    if not row["ingredients"]:
        return row["variant"].cost_price
    cost = sum(variants[key].cost_price * qty for key, qty in row["ingredients"].items())
    return (cost / row["base_qty"]).quantize(Decimal("0.0001"))


def consume(row, variants, item, sale, warehouse, user):
    for key, qty in sorted(row["ingredients"].items()):
        variant = variants[key]
        for batch, part in stock.allocate(variant, warehouse, qty):
            movement = stock.post_movement(
                warehouse=warehouse, variant=variant, batch=batch, quantity=-part, allow_negative=False,
                movement_type=StockMovement.Type.POS_SALE, unit_cost=variant.cost_price, user=user,
                reference_type="sale", reference_id=sale.pk, reference_label=sale.number,
                note=f"Recipe · {item.product_name} · line {item.pk}",
            )
            IngredientUsage.objects.create(item=item, movement=movement, quantity=part, unit_cost=variant.cost_price)
