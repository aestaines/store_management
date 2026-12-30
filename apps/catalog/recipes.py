from collections import defaultdict, deque
from decimal import Decimal
from fractions import Fraction

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q

from .business_scope import business_variants
from .models import ProductVariant, RecipeIngredient, UnitConversion


def ingredients(business_id):
    return business_variants(ProductVariant.objects.all(), business_id).filter(
        is_active=True, product__is_active=True, product__made_to_order=False,
    ).select_related("product__base_unit")


def choices(groups):
    return [(group["name"], option["name"]) for group in groups for option in group["choices"]]


def measures(variants, business):
    """Build exact stock-to-measure ratios once for this business, including indirect paths."""
    rules = defaultdict(lambda: defaultdict(dict))
    units = {}
    for rule in UnitConversion.objects.filter(
        Q(product=None) | Q(product_id__in={v.product_id for v in variants}),
        Q(from_unit__business_entity_id=business) | Q(from_unit__business_entity=None),
        Q(to_unit__business_entity_id=business) | Q(to_unit__business_entity=None),
        from_unit__is_active=True, to_unit__is_active=True,
    ).select_related("from_unit", "to_unit"):
        a, b = rule.from_unit, rule.to_unit
        units[a.pk], units[b.pk] = a, b
        ratio = Fraction(rule.factor)
        rules[rule.product_id][a.pk][b.pk] = ratio
        rules[rule.product_id][b.pk][a.pk] = 1 / ratio

    result = {}
    for v in variants:
        product = v.product
        if product.pk in result:
            continue
        base = product.base_unit_id
        ratios = {base: Fraction(1)}
        queue = deque([base])
        while queue:
            current = queue.popleft()
            edges = {**rules[None].get(current, {}), **rules[product.pk].get(current, {})}
            for other, factor in edges.items():
                if other not in ratios:
                    ratios[other] = ratios[current] * factor
                    queue.append(other)
        result[product.pk] = {
            f"{pk}:{ratio.numerator}:{ratio.denominator}": (units[pk], ratio)
            for pk, ratio in ratios.items() if pk != base
        }
    return result


def editor(product, can_cost):
    options = choices(product.menu_groups)
    stock = list(ingredients(product.business_entity_id).order_by("product__name", "sku"))
    conversions = measures(stock, product.business_entity_id)
    variants, rows = [], []
    by_id = {}
    for v in stock:
        by_id[v.pk] = conversions[v.product_id]
        variants.append({"id": v.pk, "label": f"{v.sku} · {v.display_name}",
                         "unit": v.product.base_unit.abbreviation, "decimal": v.product.base_unit.allow_decimal,
                         "base": str(v.product.base_unit_id),
                         "units": [{"key": key, "label": unit.abbreviation, "decimal": unit.allow_decimal,
                                    "ratio": float(ratio)} for key, (unit, ratio) in by_id[v.pk].items()],
                         **({"cost": str(v.cost_price)} if can_cost else {})})
    for row in product.recipe.order_by("pk"):
        key = ""
        if row.measure_unit_id:
            key = next((k for k, (unit, ratio) in by_id.get(row.variant_id, {}).items()
                        if unit.pk == row.measure_unit_id and Fraction(row.quantity) * ratio == row.measure_amount),
                       "changed")
        rows.append({"id": row.variant_id, "quantity": str(row.measure_amount if key else row.quantity),
                     "measure": key, "stock": str(row.quantity),
                     "condition": options.index((row.group, row.choice)) + 1 if (row.group, row.choice) in options else 0})
    return {"options": options, "ingredients": variants, "rows": rows, "canCost": can_cost}


def replace(product, post):
    columns = [post.getlist(k) for k in ("ingredient", "amount", "condition")]
    columns.append(post.getlist("measure") if "measure" in post else [""] * len(columns[0]))
    if len(set(map(len, columns))) != 1 or len(columns[0]) > 100:
        raise ValueError("Enter up to 100 complete recipe rows.")
    if not columns[0] and post.get("clear_recipe") != "yes":
        raise ValueError("Add at least one ingredient or confirm removal of the recipe.")
    options = [("", ""), *choices(product.menu_groups)]
    amount = forms.DecimalField(min_value=Decimal("0.001"), max_digits=14, decimal_places=3)
    ids = {int(v) for v in columns[0] if v.isascii() and v.isdigit() and len(v) <= 18}
    available = {str(v.pk): v for v in ingredients(product.business_entity_id).filter(
        pk__in=ids).select_for_update().order_by("pk")}
    rows = []
    seen = set()
    conversions = measures(available.values(), product.business_entity_id)
    for key, value, condition, measure in zip(*columns):
        v = available.get(key)
        if not v or condition not in {str(i) for i in range(len(options))}:
            raise ValueError("Select an active stock ingredient and a valid menu choice.")
        if (key, condition) in seen:
            raise ValueError("Combine duplicate ingredients for the same choice into one quantity.")
        seen.add((key, condition))
        try:
            qty = amount.clean(value)
        except ValidationError:
            raise ValueError("Enter positive ingredient quantities with up to three decimal places.")
        unit = v.product.base_unit
        original = None
        if measure and measure != str(unit.pk):
            match = conversions[v.product_id].get(measure)
            if not match:
                raise ValueError(f"Review the conversion for {v.display_name} before saving.")
            unit, ratio = match
            original = qty
            thousandths = Fraction(qty) * 1000 / ratio
            if thousandths.denominator != 1 or thousandths > 99999999999999:
                raise ValueError(f"{v.display_name} must convert exactly to the stock unit with up to three decimals.")
            qty = Decimal(thousandths.numerator) / 1000
        entered = original if original is not None else qty
        if not unit.allow_decimal and entered != entered.to_integral_value():
            raise ValueError(f"Enter whole {unit.abbreviation} for {v.display_name} or choose a smaller unit.")
        group, choice = options[int(condition)]
        rows.append(RecipeIngredient(product=product, variant=v, quantity=qty, group=group, choice=choice,
                                     measure_unit=unit if original else None, measure_amount=original))
    product.recipe.all().delete()
    RecipeIngredient.objects.bulk_create(rows)
    product.save(update_fields=["updated_at"])
