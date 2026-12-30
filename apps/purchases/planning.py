"""Warehouse replenishment using the existing draft, approval and receiving workflow."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING

from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Max, Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.catalog.services import conversion_factor, ConversionError
from apps.core import store_inventory, store_purchasing
from apps.core.inventory_overview_pilot import overview_visible
from apps.core.utils import listing_pagination
from apps.core.workspace_filters import selected_id
from apps.inventory.models import StockLevel
from apps.inventory.monitor import COVER, WINDOW, stock_rows
from apps.inventory.selectors import matching_stock
from apps.inventory.services import q3
from apps.suppliers.models import SupplierProduct
from . import services
from .models import PurchaseOrderItem, PurchaseOrder

Status = PurchaseOrder.Status
INCOMING = (Status.APPROVED, Status.PARTIAL)
OPEN = (Status.DRAFT, Status.PENDING, *INCOMING)


def allowed(actor, scope):
    return (store_inventory.enabled() and store_purchasing.enabled()
            and overview_visible(actor, scope)
            and store_purchasing.visible(actor, scope, "purchases:order_create")
            and store_purchasing.visible(actor, scope, "suppliers:supplier_product_add"))


def prepare_quantities(rows, access, location, *, exclude_order=None):
    ids = [row["pk"] for row in rows]
    products = access.variants.select_related("product__base_unit", "product__purchase_unit").in_bulk(ids)
    outstanding = defaultdict(list)
    orders = access.orders().filter(warehouse=location, status__in=OPEN)
    if exclude_order:
        orders = orders.exclude(pk=exclude_order.pk)
    for item in PurchaseOrderItem.objects.filter(
            purchase_order__in=orders, variant_id__in=ids, received_quantity__lt=F("quantity")
    ).select_related("purchase_order", "unit"):
        outstanding[item.variant_id].append(item)

    for row in rows:
        pk = row["pk"]
        variant = row["variant"] = products[pk]
        product = variant.product
        unit = row["unit"] = product.unit_for_purchase
        row.update(planned=Decimal(0), incoming=Decimal(0), lines=outstanding[pk])
        try:
            for line in outstanding[pk]:
                if line.unit.business_entity_id not in (None, access.business_id):
                    raise ConversionError
                factor = conversion_factor(line.unit, product.base_unit, product)
                row["incoming" if line.purchase_order.status in INCOMING else "planned"] += q3(
                    line.remaining_quantity * factor)
            gap = row["order"] - row["planned"] - row["incoming"]
            if not row["order"] and not outstanding[pk]:
                continue
            if gap <= 0:
                row["reason"] = "Covered by open orders"
                continue
            factor = conversion_factor(unit, product.base_unit, product)
            precision = Decimal("0.001") if unit.allow_decimal else Decimal(1)
            qty = (gap / factor).quantize(precision, rounding=ROUND_CEILING)
            if qty >= 10**11 or q3(qty * factor) >= 10**11:
                row["reason"] = "Quantity exceeds supported limits"
                continue
        except ConversionError:
            row["reason"] = "Review unit conversions"
            continue
        row["buy"], row["factor"] = qty, factor


def lead_requirement(row, lead):
    """The usual minimum and reorder rules remain floors for each supplier."""
    if not lead or not row.get("daily"):
        return row["baseline"]
    gap = row["sold"] * (COVER + lead) / WINDOW - row["available"]
    return max(row["baseline"], gap.quantize(row["step"], rounding=ROUND_CEILING))


def candidates(rows, offers, today):
    # Use the longest valid lead only to find candidates before pagination.
    # Every selectable supplier gets an independent calculation below.
    leads = dict(offers.filter(lead_time_days__lte=(today.max - today).days)
                 .order_by().values("variant_id").annotate(days=Max("lead_time_days"))
                 .values_list("variant_id", "days"))
    for row in rows:
        row["baseline"] = row["order"]
        row["daily"] = max(Decimal(0), row["sold"]) / WINDOW
        if lead_requirement(row, leads.get(row["pk"])):
            yield row


def prepare(rows, access, location, revision, today):
    ids = [row["pk"] for row in rows]
    offers = defaultdict(list)
    for offer in SupplierProduct.objects.filter(
            supplier__in=access.suppliers.filter(is_active=True), variant_id__in=ids
    ).select_related("supplier").order_by("supplier__name", "pk"):
        leads = offer.lead_time_days
        offer.due = today + timedelta(days=leads) if leads is not None and leads <= (today.max - today).days else None
        offers[offer.variant_id].append(offer)

    # A serving plan has fixed shortages. Only inventory forecasts vary by supplier.
    calculations = defaultdict(list)
    for row in rows:
        for offer in offers[row["pk"]] or [None]:
            line = row.copy()
            if "baseline" in row and offer and offer.due:
                line["order"] = lead_requirement(row, offer.lead_time_days)
            calculations[row["pk"]].append((offer, line))
    prepare_quantities([line for group in calculations.values() for _, line in group], access, location)
    signer = signing.Signer(salt="purchase-planning")
    for row in rows:
        options = calculations[row["pk"]]
        # Show the smallest actionable requirement until a supplier is chosen.
        options.sort(key=lambda pair: ("buy" not in pair[1], pair[1]["order"]))
        row.update(options[0][1])
        row["offers"] = []
        for offer, line in options:
            if not offer:
                if "buy" in line:
                    row["reason"] = "Link an active supplier in the supplier catalogue"
                continue
            if "buy" not in line:
                row.setdefault("skipped", []).append((offer, line.get("reason", "Stock sufficient")))
                continue
            row["offers"].append(offer)
            offer.buy = line["buy"]
            offer.needed = line["order"]
            offer.cents = int(PurchaseOrderItem(quantity=offer.buy, unit_cost=offer.last_cost).line_total * 100)
            if offer.due and row.get("daily"):
                offer.risk = row["available"] * WINDOW < row["sold"] * offer.lead_time_days
            # Recompute on POST under the purchasing workspace lock. No posted prices or amounts.
            offer.token = signer.signature(str((revision, location.pk, row["pk"], line["unit"].pk,
                                                line["factor"], offer.buy, offer.pk, offer.supplier_id,
                                                offer.last_cost, today, offer.lead_time_days, offer.needed,
                                                line["incoming"], line["planned"])))


@transaction.atomic
def create_drafts(request, rows, branch, location, today, *, notes="Inventory replenishment"):
    selected = {k: v for k, v in request.POST.items() if k.startswith("line_") and v}
    if not selected:
        raise services.PurchaseError("Choose a supplier for at least one product.")
    groups = defaultdict(list)
    for row in rows:
        token = selected.pop(f"line_{row['pk']}", None)
        if not token:
            continue
        offer = next((o for o in row.get("offers", []) if o.token == token), None)
        if not offer:
            raise services.PurchaseError("The plan changed. Review the refreshed quantities and suppliers.")
        groups[offer.supplier].append((offer, row))
    if selected:
        raise services.PurchaseError("Selection changed. Review this page before creating drafts.")
    created = []
    for supplier, entries in groups.items():
        dates = [offer.due for offer, _ in entries]
        lines = [dict(variant=row["variant"], quantity=offer.buy, unit_cost=offer.last_cost)
                 for offer, row in entries]
        if sum(offer.cents for offer, _ in entries) >= 10**14:
            raise services.PurchaseError("Order total exceeds the supported amount.")
        po = services.save_order(user=request.user, branch=branch, supplier=supplier, warehouse=location,
                                 order_date=today, expected_date=max(dates) if all(dates) else None,
                                 discount_amount=0, tax_rate=0, notes=notes,
                                 lines=lines, request=request)
        created.append(po.number)
    return created


def planner(request, scope, access, ctx):
    serving = "servings" in request.GET
    filters = {"plan", "location", "page", "per_page", "servings" if serving else "q"}
    if (not allowed(request.user, scope) or request.GET.get("plan") != "1"
            or set(request.GET) - filters):
        raise PermissionDenied
    locations = access.warehouses.filter(is_active=True).order_by("name", "pk")
    choices = list(locations.values_list("pk", "name"))
    selected = selected_id(request, "location", choices)
    location = locations.get(pk=selected) if selected else None
    today = timezone.localdate()
    query = request.GET.get("q", "").strip()[:100]
    rows = []
    notes = "Inventory replenishment"
    if serving:
        from .serving_orders import shortages
        from apps.sales.services import SaleError
        try:
            rows = shortages(scope, location, request.GET["servings"], ctx)
        except SaleError as exc:
            messages.error(request, str(exc))
            return redirect(ctx["serving_url"])
        notes = f"Serving plan · {ctx['serving_count']} servings · ingredient shortages"
    elif location:
        variants = access.variants.filter(is_active=True, product__is_active=True)
        if query:
            variants = variants.filter(Q(sku__icontains=query) | Q(product__name__icontains=query)
                                       | Q(name__icontains=query))
        levels = StockLevel.objects.filter(matching_stock(), warehouse=location, variant__in=variants)
        movement = store_inventory.visible(request.user, scope, "inventory:movement_list")
        stock = stock_rows(variants, [location], levels, movement, today)
        if movement:
            catalogue = SupplierProduct.objects.filter(
                supplier__in=access.suppliers.filter(is_active=True), variant__in=variants)
            rows = list(candidates(stock, catalogue, today))
            ctx.update(forecast=True, window=WINDOW, cover=COVER)
        else:
            rows = [r for r in stock if r["order"]]
    paging = listing_pagination(request, rows)
    page = paging["page_obj"]
    if location and rows:
        prepare(page, access, location, scope.revision, today)
    if request.method == "POST":
        if not location:
            raise PermissionDenied
        try:
            created = create_drafts(request, page, ctx["branch"], location, today, notes=notes)
        except services.PurchaseError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Drafts created for review · " + ", ".join(created))
            return redirect(reverse("purchases:order_list") + f"?status=draft&location={location.pk}")
    return render(request, "purchases/planning.html", dict(
        ctx, locations=choices, location=location, q=query, **paging))
