"""Read-only serving plans using the POS recipe and reservation rules."""
import json
from collections import defaultdict
from decimal import Decimal

from django.shortcuts import render

from apps.catalog.menu import revision
from apps.sales.recipes import recipe_supply, requirements, selected
from apps.sales.services import SaleError, menu_selection, money


def calculate(lines, variants, location, show_cost):
    products = {variants[line["id"]].product_id for line in lines}
    recipes, ingredients, balances = recipe_supply(products, location)
    demand = defaultdict(Decimal)
    sources = defaultdict(list)
    for line in lines:
        variant = variants[line["id"]]
        product = variant.product
        selection = line.get("selection")
        _, _, description = menu_selection(product, selection)
        needs = requirements(recipes[product.pk], selected(product, selection))
        if not needs:
            raise SaleError(f"No ingredients configured for {variant.display_name} with these choices.")
        for key, amount in needs.items():
            if key not in ingredients:
                raise SaleError(f"An ingredient in {variant.display_name} is unavailable. Review its recipe.")
            used = amount * line["qty"]
            demand[key] += used
            sources[key].append((variant, description, line["qty"], used))

    rows = []
    total = Decimal(0)
    for key, needed in demand.items():
        item = ingredients[key]
        available = balances[key]
        shortage = max(0, needed - available)
        cost = item.cost_price * needed if show_cost and item.cost_price > 0 else None
        if cost is None:
            total = None
        elif total is not None:
            total += cost
        rows.append(dict(item=item, needed=needed, available=available, shortage=shortage,
                         remaining=available - needed, sources=sources[key],
                         cost=money(cost) if cost is not None else None))
    rows.sort(key=lambda row: (not row["shortage"], row["item"].display_name, row["item"].sku))
    return dict(rows=rows, shortages=sum(bool(row["shortage"]) for row in rows),
                servings=sum(line["qty"] for line in lines),
                total=money(total) if total is not None else None)


def planner(request, menu, locations, location, branch, show_cost):
    variants = {v.pk: v for v in menu.select_related("product").order_by("product__name", "sku")}
    options = [dict(id=v.pk, label=f"{v.sku} · {v.display_name}", revision=revision(v.product.menu_groups),
                    groups=[dict(name=g["name"], mode=g["mode"], choices=[c["name"] for c in g["choices"]])
                            for g in v.product.menu_groups]) for v in variants.values()]
    lines = []
    result = None
    error = ""
    raw = request.GET.getlist("line")
    if raw and location:
        try:
            if len(raw) > 30:
                raise ValueError
            for value in raw:
                line = json.loads(value)
                if (not isinstance(line, dict) or type(line.get("id")) is not int or line["id"] not in variants
                        or type(line.get("qty")) is not int or not 1 <= line["qty"] <= 9999):
                    raise ValueError
                menu_selection(variants[line["id"]].product, line.get("selection"))
                lines.append(line)
            result = calculate(lines, variants, location, show_cost)
        except (ValueError, RecursionError):
            error = "Check the menu items and enter 1–9,999 whole servings per line, up to 30 lines."
        except SaleError as exc:
            error = str(exc)
    purchase_url = None
    if result and result["shortages"]:
        from apps.purchases import planning, serving_orders
        scope = request.inventory_overview_workspace
        if planning.allowed(request.user, scope):
            purchase_url = serving_orders.review_url(scope, location, lines)
    return render(request, "inventory/serving_plan.html", {
        "purchase_url": purchase_url,
        "branch": branch, "location": location, "locations": locations, "options": options,
        "lines": lines, "result": result, "error": error, "show_cost": show_cost,
    })
