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


def requirements(components, picks):
    quantities = defaultdict(Decimal)
    for part in components:
        if not part.group or (part.group, part.choice) in picks:
            quantities[part.variant_id] += part.quantity
    return quantities


def capacity(product, components, selection, balances, names, *, include_choices=False):
    """Largest number of identical servings. Optional extras apply only when selected."""
    from itertools import product as combinations
    from math import prod
    from .services import menu_selection

    if selection is not None:
        menu_selection(product, selection)
        possibilities = [selected(product, selection)]
    else:
        linked = {part.group for part in components if part.group}
        required = [[(group["name"], choice["name"]) for choice in group["choices"]]
                    for group in product.menu_groups if group["mode"] == "one" and group["name"] in linked]
        # A large option matrix is evaluated only after the cashier makes a selection.
        if prod(map(len, required)) > 256:
            return {"left": None, "choose": True}
        possibilities = combinations(*required)
    best = None
    for picks in possibilities:
        needs = requirements(components, picks)
        if not needs:
            return {"left": None, "choose": bool(components and selection is None)}
        count, key = min((int(balances[k] // amount) if balances[k] >= 0 else -1, k)
                         for k, amount in needs.items())
        count = max(0, count)
        if best is None or count > best["left"]:
            best = {"left": count, "limited_by": names.get(key, "Unavailable ingredient"),
                    "short": balances[key] < 0}
            if include_choices:
                best["choices"] = dict(picks)
    return best


def recipe_supply(products, warehouse, exclude_hold=None, *, exclude_kiosk=None):
    """Load one location's sellable ingredients for a business-scoped menu."""
    recipes = defaultdict(list)
    keys = set()
    for part in RecipeIngredient.objects.filter(product_id__in=products):
        recipes[part.product_id].append(part)
        keys.add(part.variant_id)
    ingredients = business_variants(
        ProductVariant.objects.all(), warehouse.store.business_entity_id).filter(
            pk__in=keys, is_active=True, product__is_active=True, product__made_to_order=False,
        ).select_related("product__base_unit").in_bulk()
    balances = stock.available_quantities(ingredients.keys(), warehouse, exclude_hold, exclude_kiosk=exclude_kiosk)
    return recipes, ingredients, balances


def serving_counts(targets, cart, store, warehouse, exclude_hold=None, *, featured_only=False, exclude_kiosk=None):
    """Read only. Share stock and reservation queries across visible products."""
    from apps.catalog.services import conversion_factor, ConversionError
    from apps.core.authorization_scope import valid_scope_id
    from .services import merge_lines

    if (not isinstance(targets, list) or not 1 <= len(targets) <= 64
            or any(not isinstance(t, dict) or not valid_scope_id(t.get("id")) for t in targets)):
        raise stock.StockError("Invalid menu request.")
    ids = {t["id"] for t in targets}
    menu = business_variants(ProductVariant.objects.all(), store.business_entity_id).filter(
        pk__in=ids, product__made_to_order=True, is_active=True, product__is_active=True,
    ).select_related("product")
    if featured_only:
        menu = menu.filter(product__featured=True)
    menu = menu.in_bulk()
    if len(menu) != len(ids):
        raise stock.StockError("Menu changed. Refresh the POS.")
    products = {v.product_id for v in menu.values()}
    products.update(line["variant"].product_id for line in cart if line["variant"].product.made_to_order)
    recipes, ingredients, balances = recipe_supply(products, warehouse, exclude_hold, exclude_kiosk=exclude_kiosk)
    names = {key: variant.display_name for key, variant in ingredients.items()}
    for row in merge_lines(cart).values():
        v = row["variant"]
        p = v.product
        qty = stock.q3(row["quantity"])
        if not qty.is_finite() or qty <= 0:
            raise stock.StockError("Check cart quantities.")
        if p.made_to_order:
            for key, amount in requirements(recipes[p.pk], selected(p, row["selection"])).items():
                balances[key] -= amount * qty
        elif v.pk in ingredients:
            try:
                balances[v.pk] -= stock.q3(qty * conversion_factor(p.unit_for_sale, p.base_unit, p))
            except ConversionError as exc:
                raise stock.StockError(str(exc))
    return [capacity(menu[t["id"]].product, recipes[menu[t["id"]].product_id],
                     t.get("selection"), balances, names) for t in targets]


def stock_requirements(lines, store):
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
        # A measured portion may split a pack. Plain whole-unit lines must still be integral.
        row["whole_units"] = requirements(
            (part for part in recipes[product.pk] if not part.measure_unit_id), picks)
        for key, per_serving in requirements(recipes[product.pk], picks).items():
            ingredients.add(key)
            amount = per_serving * row["quantity"]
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
                plain = row["whole_units"][key] * row["quantity"]
                if amount != stock.q3(amount) or (not unit.allow_decimal and plain != plain.to_integral_value()):
                    raise stock.StockError(f"Check the recipe quantity for {variants[key].display_name} ({unit.abbreviation}).")

    return variants, amounts, ingredients


def plan_stock(lines, warehouse, store, exclude_hold=None):
    variants, amounts, ingredients = stock_requirements(lines, store)
    # Sealed packages already own their lot balance. Only loose lines need a hold.
    for row in lines:
        if row.get("package"):
            amounts[row["variant"].pk] -= row["base_qty"]
    amounts = {key: qty for key, qty in amounts.items() if qty}
    for key in sorted(amounts):
        v = variants[key]
        if (key not in ingredients and store.allow_negative_stock and not stock.has_quarantine(v, warehouse)
                and not stock.StockReservation.active().filter(warehouse=warehouse, variant=v,
                                                              reference_type="online_order").exists()):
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
