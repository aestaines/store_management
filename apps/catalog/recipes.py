from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

from .business_scope import business_variants
from .models import ProductVariant, RecipeIngredient


def ingredients(business_id):
    return business_variants(ProductVariant.objects.all(), business_id).filter(
        is_active=True, product__is_active=True, product__made_to_order=False,
    ).select_related("product__base_unit")


def choices(groups):
    return [(group["name"], option["name"]) for group in groups for option in group["choices"]]


def editor(product, can_cost):
    options = choices(product.menu_groups)
    variants = [{"id": v.pk, "label": f"{v.sku} · {v.display_name}", "unit": v.product.base_unit.abbreviation,
                 "decimal": v.product.base_unit.allow_decimal, **({"cost": str(v.cost_price)} if can_cost else {})}
                for v in ingredients(product.business_entity_id).order_by("product__name", "sku")]
    rows = [{"id": row.variant_id, "quantity": str(row.quantity),
             "condition": options.index((row.group, row.choice)) + 1 if (row.group, row.choice) in options else 0}
            for row in product.recipe.order_by("pk")]
    return {"options": options, "ingredients": variants, "rows": rows, "canCost": can_cost}


def replace(product, post):
    columns = [post.getlist(k) for k in ("ingredient", "amount", "condition")]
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
    for key, value, condition in zip(*columns):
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
        if not v.product.base_unit.allow_decimal and qty != qty.to_integral_value():
            raise ValueError(f"{v.display_name} requires a whole number of base units.")
        group, choice = options[int(condition)]
        rows.append(RecipeIngredient(product=product, variant=v, quantity=qty, group=group, choice=choice))
    product.recipe.all().delete()
    RecipeIngredient.objects.bulk_create(rows)
    product.save(update_fields=["updated_at"])
