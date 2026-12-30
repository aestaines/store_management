"""Per-location capacity for made-to-order products in the selected branch."""
from collections import defaultdict
from decimal import Decimal

from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render

from apps.catalog.business_scope import business_variants
from apps.catalog.models import ProductVariant, UnitOfMeasurement
from apps.core import store_inventory
from apps.sales.recipes import capacity, recipe_supply, requirements
from apps.sales.services import money


LOW = 5
STATES = {
    "out": ("Sold out", "danger"),
    "low": ("Low", "warning"),
    "available": ("Available", "success"),
    "options": ("Depends on options", "info"),
    "missing": ("No recipe", "secondary"),
}


def estimate(variant, branch, parts, ingredients, choices):
    """Retail estimate for the same required options used to calculate servings."""
    product = variant.product
    price = variant.selling_price
    selected = {}
    for group in product.menu_groups:
        if group["mode"] != "one":
            continue
        # Required options with identical ingredient usage tie. Use the first.
        name = group["name"]
        choice = next((c for c in group["choices"] if c["name"] == choices.get(name)), group["choices"][0])
        selected[name] = choice["name"]
        price += Decimal(choice["price"])
    needs = requirements(parts, selected.items())
    if not needs or any(k not in ingredients or ingredients[k].cost_price <= 0 for k in needs):
        return None
    cost = money(sum(ingredients[k].cost_price * qty for k, qty in needs.items()))
    net = price
    if product.tax_type == "vat" and branch.prices_include_tax and branch.vat_rate > 0:
        net -= money(price - price / (1 + branch.vat_rate / Decimal(100)))
    profit = net - cost
    return dict(cost=cost, net=net, profit=profit, margin=money(profit * 100 / net) if net else None,
                choices=[f"{name} · {value}" for name, value in selected.items()])


def active_menu(business_id):
    return business_variants(ProductVariant.objects.all(), business_id).filter(
        product__made_to_order=True, product__is_active=True, is_active=True)


def dashboard(request, branch, allowed, wh_id):
    locations = allowed.filter(is_active=True).order_by("-is_default", "name", "pk")
    location = locations.filter(pk=wh_id).first() if wh_id else locations.first()
    term = request.GET.get("q", "").strip()[:100]
    state = request.GET.get("state", "")
    menu = active_menu(branch.business_entity_id)
    featured = request.GET.get("featured") == "1"
    shared = request.GET.get("shared") == "1"
    ingredient = request.GET.get("ingredient", "")
    show_cost = store_inventory.report_allowed(request, "stock", "view_cost")
    if "plan" in request.GET:
        from .serving_plan import planner
        return planner(request, menu, locations, location, branch, show_cost)
    rows = []
    totals = dict.fromkeys(STATES, 0)
    users = defaultdict(set)
    focus = None
    if location:
        # Compute sharing before search, status and pagination. Variants of the
        # same product use one recipe and must not inflate the recipe count.
        menu = list(menu.select_related("product").order_by("product__name", "sku"))
        recipes, ingredients, balances = recipe_supply({v.product_id for v in menu}, location)
        names = {key: v.display_name for key, v in ingredients.items()}
        for product_id, components in recipes.items():
            for part in components:
                if part.variant_id in ingredients:
                    users[part.variant_id].add(product_id)
        if ingredient:
            focus = next((item for key, item in ingredients.items() if str(key) == ingredient), None)
        for variant in menu:
            product = variant.product
            if featured and not product.featured:
                continue
            parts = recipes[product.pk]
            keys = {p.variant_id for p in parts if p.variant_id in ingredients}
            if ingredient and (not focus or focus.pk not in keys):
                continue
            if shared and not any(len(users[k]) > 1 for k in keys):
                continue
            if term:
                fields = [variant.sku, variant.display_name, product.name]
                for key in keys:
                    fields.extend((names[key], ingredients[key].sku))
                if not any(term.casefold() in field.casefold() for field in fields):
                    continue
            result = capacity(product, parts, None, balances, names, include_choices=show_cost)
            left = result["left"]
            if left is None:
                key = "options" if parts else "missing"
            elif left == 0:
                key = "out"
            else:
                key = "low" if left <= LOW else "available"
            totals[key] += 1
            if not state or key == state:
                rows.append(dict(variant=variant, photo=variant.image or product.image,
                                 status=STATES[key], **result))

    page = Paginator(rows, 20).get_page(request.GET.get("page"))
    unit_ids = {p.measure_unit_id for row in page for p in recipes[row["variant"].product_id]
                if p.measure_unit_id}
    units = UnitOfMeasurement.objects.filter(
        Q(business_entity_id=branch.business_entity_id) | Q(business_entity__isnull=True)
    ).in_bulk(unit_ids)
    for row in page:
        variant = row["variant"]
        components = recipes[variant.product_id]
        row["parts"] = [
            (part, ingredients.get(part.variant_id), balances[part.variant_id], units.get(part.measure_unit_id))
            for part in components
        ]
        row["shared"] = [
            (ingredients[key], balances[key], len(users[key]))
            for key in sorted({part.variant_id for part in components if len(users[part.variant_id]) > 1},
                              key=names.get)
        ]
        if show_cost and "choices" in row:
            row["estimate"] = estimate(variant, branch, components, ingredients, row["choices"])
    return render(request, "inventory/menu_availability.html", {
        "branch": branch, "locations": locations, "location": location, "page": page,
        "q": term, "state": state, "featured": featured, "low": LOW, "show_cost": show_cost,
        "shared": shared, "focus": focus, "ingredient": ingredient,
        "remaining": balances[focus.pk] if focus else None,
        "usage_count": len(users[focus.pk]) if focus else 0,
        "states": [(key, label, totals[key]) for key, (label, _) in STATES.items()],
        "adjust": store_inventory.visible(request.user, request.inventory_overview_workspace, "inventory:adjust"),
    })
