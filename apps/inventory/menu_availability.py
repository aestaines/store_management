"""Per-location capacity for made-to-order products in the selected branch."""
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render

from apps.catalog.business_scope import business_variants
from apps.catalog.models import ProductVariant, UnitOfMeasurement
from apps.core import store_inventory
from apps.sales.recipes import capacity, recipe_supply


LOW = 5
STATES = {
    "out": ("Sold out", "danger"),
    "low": ("Low", "warning"),
    "available": ("Available", "success"),
    "options": ("Depends on options", "info"),
    "missing": ("No recipe", "secondary"),
}


def dashboard(request, branch, allowed, wh_id):
    locations = allowed.filter(is_active=True).order_by("-is_default", "name", "pk")
    location = locations.filter(pk=wh_id).first() if wh_id else locations.first()
    term = request.GET.get("q", "").strip()[:100]
    state = request.GET.get("state", "")
    menu = business_variants(ProductVariant.objects.all(), branch.business_entity_id).filter(
        product__made_to_order=True, product__is_active=True, is_active=True)
    if term:
        menu = menu.filter(Q(product__name__icontains=term) | Q(sku__icontains=term) | Q(name__icontains=term))
    if request.GET.get("featured") == "1":
        menu = menu.filter(product__featured=True)

    rows = []
    totals = dict.fromkeys(STATES, 0)
    if location:
        menu = list(menu.select_related("product").order_by("product__name", "sku"))
        recipes, ingredients, balances = recipe_supply({v.product_id for v in menu}, location)
        names = {key: v.display_name for key, v in ingredients.items()}
        for variant in menu:
            product = variant.product
            parts = recipes[product.pk]
            result = capacity(product, parts, None, balances, names)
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
        row["parts"] = [
            (part, ingredients.get(part.variant_id), balances[part.variant_id], units.get(part.measure_unit_id))
            for part in recipes[row["variant"].product_id]
        ]
    return render(request, "inventory/menu_availability.html", {
        "branch": branch, "locations": locations, "location": location, "page": page,
        "q": term, "state": state, "featured": request.GET.get("featured") == "1", "low": LOW,
        "states": [(key, label, totals[key]) for key, (label, _) in STATES.items()],
        "adjust": store_inventory.visible(request.user, request.inventory_overview_workspace, "inventory:adjust"),
    })
