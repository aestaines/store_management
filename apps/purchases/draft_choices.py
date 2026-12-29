"""Scoped purchase-unit prices and location stock for manual drafts."""
import json
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone

from apps.catalog.services import ConversionError, conversion_factor
from apps.core import store_inventory, store_purchasing
from apps.core.inventory_overview_pilot import overview_visible
from apps.core.tables import format_qty
from apps.core.workspace_filters import selected_id
from apps.inventory.models import StockLevel
from apps.inventory.monitor import stock_rows
from apps.inventory.selectors import matching_stock
from apps.suppliers.models import SupplierProduct
from .planning import prepare_quantities


def stock_access(actor, scope):
    return store_inventory.enabled() and overview_visible(actor, scope)


def choices(request, scope, access, variants, po, show_stock):
    params = request.GET
    modes = set(params) & {"lookup", "populate", "skus"}
    if (request.headers.get("X-Workspace-Revision") != scope.revision or len(modes) != 1
            or set(params) - modes - {"location", "supplier"}):
        raise PermissionDenied
    locations = access.warehouses.filter(is_active=True)
    location_id = selected_id(request, "location", locations.values_list("pk", "name"))
    supplier = None
    if params.get("supplier"):
        supplier = selected_id(request, "supplier", access.suppliers.filter(is_active=True).values_list("pk", "name"))
    location = locations.get(pk=location_id) if show_stock and location_id else None
    bulk = params.get("populate")
    if bulk is not None:
        if not location or bulk not in ("low", "out"):
            raise PermissionDenied
    elif "skus" in params:
        try:
            skus = json.loads(params["skus"])
        except (ValueError, RecursionError):
            raise PermissionDenied
        if not isinstance(skus, list) or len(skus) > 100 or any(
                not isinstance(s, str) or len(s) > 40 for s in skus):
            raise PermissionDenied
        variants = variants.filter(sku__in=skus)
    else:
        term = params["lookup"].strip()[:80]
        found = variants.filter(Q(sku__icontains=term) | Q(product__name__icontains=term)
                                | Q(name__icontains=term)).order_by("sku")
        ids = list(found.values_list("pk", flat=True)[:25])
        if term:
            ids.extend(variants.filter(sku__iexact=term).values_list("pk", flat=True))
        variants = variants.filter(pk__in=ids)

    today = timezone.localdate()
    skipped = 0
    if location:
        levels = StockLevel.objects.filter(matching_stock(), warehouse=location, variant__in=variants)
        movement = bool(bulk) and store_inventory.visible(request.user, scope, "inventory:movement_list")
        rows = [r for r in stock_rows(variants, [location], levels, movement, today)
                if not bulk or r["state"] == bulk]
    else:
        rows = [{"pk": pk} for pk in variants.values_list("pk", flat=True)]
    if bulk:
        # The draft form caps orders at 100 lines. Allow for existing lines and covered candidates.
        candidates = rows
        rows = []
        for offset in range(0, len(candidates), 100):
            batch = candidates[offset:offset + 100]
            prepare_quantities(batch, access, location, exclude_order=po)
            for row in batch:
                if row.get("reason"):
                    skipped += 1
                else:
                    rows.append(row)
            if len(rows) > 200:
                break
        rows = rows[:201]
    ids = [row["pk"] for row in rows]
    prices = {}
    if supplier and store_purchasing.visible(request.user, scope, "suppliers:supplier_product_add"):
        prices = dict(SupplierProduct.objects.filter(supplier_id=supplier, variant_id__in=ids,
                                                     last_cost__gt=0).values_list("variant_id", "last_cost"))
    can_cost = show_stock and store_inventory.report_visible(request.user, scope, "stock", "view_cost")
    products = variants.in_bulk(ids)
    results = []
    for row in rows:
        variant = products[row["pk"]]
        product = variant.product
        unit = product.unit_for_purchase
        cost = prices.get(variant.pk)
        source = "Supplier catalogue" if cost else ""
        if not cost and can_cost and variant.cost_price > 0:
            try:
                factor = conversion_factor(unit, product.base_unit, product)
                cost = (variant.cost_price * factor).quantize(Decimal("0.0001"))
                if 0 < cost < 10**10:
                    source = "Product cost"
                else:
                    cost = None
            except ConversionError:
                pass
        label = f"{variant.display_name} · {unit.abbreviation}"
        if location:
            label += f" · Available {format_qty(row['available'])} {product.base_unit.abbreviation}"
        results.append({"sku": variant.sku, "label": label, "unit": unit.abbreviation,
                        "cost": format_qty(cost) if cost else "", "source": source,
                        "quantity": format_qty(row["buy"]) if row.get("buy") else ""})
    if "lookup" in params:
        results.sort(key=lambda item: (item["sku"].casefold() != term.casefold(), item["sku"]))
        results = results[:25]
    return JsonResponse({"results": results, "skipped": skipped})
