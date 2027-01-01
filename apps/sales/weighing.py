"""Branch-specific counter labels. Only checkout consumes a package."""
import re
import secrets
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from django.db import transaction

from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.accounts.tenant_access import tenant_stores
from apps.catalog import ean
from apps.catalog.business_scope import business_variants
from apps.catalog.models import ProductBarcode, ProductVariant
from apps.catalog.scales import validate_mode
from apps.catalog.services import ConversionError, conversion_factor
from apps.inventory import services as stock
from .models import WeighedPackage


def catalogue(warehouse):
    return business_variants(ProductVariant.objects.select_related(
        "product__category", "product__base_unit", "product__selling_unit"),
        warehouse.store.business_entity_id).filter(
        measure_mode="weight", is_active=True, product__is_active=True,
        product__made_to_order=False, selling_price__gt=0, stock_levels__warehouse=warehouse).distinct()


def levels(warehouse, variant):
    rows = stock._sellable_levels(warehouse, timezone.localdate()).filter(
        variant=variant, quantity__gt=F("quarantined")).select_related("batch")
    if variant.product.track_batches:
        rows = rows.exclude(batch=None)
    if variant.product.track_expiry:
        rows = rows.exclude(batch__expiry_date=None)
    return rows.annotate(loose=F("quantity") - F("quarantined") - F("packed")).order_by(F("batch__expiry_date").asc(nulls_last=True), "pk")


def check_package(pack, warehouse, variant, *, lock=False):
    if (not pack or pack.status not in ("issued", "shelf") or pack.warehouse_id != warehouse.pk
            or pack.variant_id != variant.pk or variant.measure_mode != "weight"
            or (pack.mode == "legacy" and pack.rate != variant.selling_price) or not variant.is_active or not variant.product.is_active):
        raise ValueError("Package unavailable, sold or repriced. Check the label at the weighing station.")
    validate_mode(variant.product, "weight")
    rows = levels(warehouse, variant).filter(batch_id=pack.batch_id)
    level = (rows.select_for_update() if lock else rows).first()
    try:
        base = stock.q3(pack.kg * conversion_factor(variant.product.unit_for_sale,
                                                  variant.product.base_unit, variant.product))
    except ConversionError as exc:
        raise ValueError(str(exc)) from exc
    if (not level or base <= 0 or base > level.quantity - level.quarantined
            or (pack.reserved and (pack.reserved != base or level.packed < base))
            or (not pack.reserved and base > level.quantity - level.quarantined - level.packed)
            or (level.batch and level.batch.expiry_date and (not pack.expiry or pack.expiry > level.batch.expiry_date))):
        raise ValueError("Insufficient stock or batch unavailable. Check the package and expiry.")
    return base


def barcodes(business, count):
    """Check a whole print run in batches, including external scale PLUs."""
    codes = set()
    for _ in range(12):
        if len(codes) == count:
            return sorted(codes)
        candidates = set()
        for _ in range(count - len(codes)):
            body = "2" + f"{secrets.randbelow(10**11):011d}"
            candidates.add(body + ean.check_digit(body))
        candidates.difference_update(WeighedPackage.objects.filter(code__in=candidates).values_list("code", flat=True))
        candidates.difference_update(ProductBarcode.objects.filter(
            business_key=business, code__in=candidates).values_list("code", flat=True))
        variants = ProductVariant.objects.filter(business_key=business)
        candidates.difference_update(variants.filter(sku__in=candidates).values_list("sku", flat=True))
        blocked = set(variants.filter(scale_plu__in=[c[2:7] for c in candidates]).values_list("scale_prefix", "scale_plu"))
        codes.update(c for c in candidates if (c[:2], c[2:7]) not in blocked)
    raise ValueError("Could not assign unique barcodes. Try again.")


@transaction.atomic
def issue(warehouse, variant, user, data, *, run=None):
    from apps.catalog.models import Product
    Product.objects.select_for_update().get(pk=variant.product_id)
    variant = catalogue(warehouse).select_for_update().get(pk=variant.pk)
    mode = data.get("mode") or "order"
    count = data.get("count", "1")
    if mode not in ("order", "shelf") or variant.pack_mode and variant.pack_mode != mode:
        raise ValueError("Choose a weighing method enabled for this variant.")
    if not re.fullmatch(r"[1-9][0-9]{0,2}", count) or int(count) > (200 if mode == "shelf" else 1):
        raise ValueError("Create 1–200 shelf packages or one customer order at a time.")
    count = int(count)
    cost = data.get("cost") or "0"
    if not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?", cost):
        raise ValueError("Enter packaging cost per package to two decimal places.")
    gross, tare = data.get("gross", ""), data.get("tare") or "0"
    if not re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,3})?", gross) or not re.fullmatch(r"[0-9]{1,8}", tare):
        raise ValueError("Enter gross kg to three decimal places and tare in whole grams.")
    grams = int(Decimal(gross) * 1000)
    if grams <= int(tare):
        raise ValueError("Gross weight must exceed tare.")
    row = next((r for r in levels(warehouse, variant).select_for_update() if str(r.pk) == data.get("level")), None)
    if not row or data.get("rate") != format(variant.selling_price, ".2f"):
        raise ValueError("Stock or price changed. Select the lot again.")
    expiry = row.batch.expiry_date if row.batch else None
    if data.get("expiry"):
        earlier = date.fromisoformat(data["expiry"])
        if earlier < timezone.localdate() or (expiry and earlier > expiry):
            raise ValueError("Choose today or later, within the source expiry.")
        expiry = earlier
    minutes = variant.order_minutes or 120
    if mode == "order" and minutes > 525600:
        raise ValueError("Set the order timeout to at most one year.")
    deadline = timezone.now() + timedelta(minutes=minutes) if mode == "order" else None
    fields = dict(warehouse=warehouse, variant=variant, operator=user, mode=mode, run=run or uuid4(),
                  current_price=variant.pack_pricing == "current", deadline=deadline, packaging_cost=Decimal(cost),
                  batch=row.batch, expiry=expiry, name=variant.display_name, rate=variant.selling_price,
                  gross_g=grams, tare_g=int(tare))
    pack = WeighedPackage(**fields)
    base = check_package(pack, warehouse, variant)
    required = base * count
    if pack.amount <= 0 or required > min(row.quantity - row.quarantined - row.packed,
                                         stock.available_for_sale(variant, warehouse)):
        raise ValueError("Insufficient loose stock for this run. Check weight, lot and reservations.")
    row.packed += required
    row.save(update_fields=["packed", "updated_at"])
    codes = barcodes(warehouse.store.business_entity_id, count)
    WeighedPackage.objects.bulk_create([
        WeighedPackage(**fields, reserved=base, code=code) for code in codes])
    return WeighedPackage.objects.get(code=codes[0])


def release(pack):
    if not pack.reserved:
        return
    from apps.inventory.models import StockLevel
    level = StockLevel.objects.select_for_update().filter(
        warehouse=pack.warehouse, variant=pack.variant, batch=pack.batch).first()
    if not level or level.packed < pack.reserved:
        raise ValueError("Packed stock is inconsistent. Reconcile the lot before continuing.")
    level.packed -= pack.reserved
    level.save(update_fields=["packed", "updated_at"])


@transaction.atomic
def resolve(request, workspace, warehouse, history):
    from apps.catalog.models import Product
    from apps.core.store_inventory import adjustment_allowed
    data = request.POST
    action, reason = data.get("action"), data.get("reason", "").strip()
    if action not in ("returned", "unpacked", "voided", "damaged", "written_off", "reweighed") or not 1 <= len(reason) <= 255:
        raise ValueError("Choose an action and enter a reason (up to 255 characters).")
    target = get_object_or_404(history, code=data.get("code"))
    Product.objects.select_for_update().get(pk=target.variant.product_id)
    pack = WeighedPackage.objects.select_for_update().get(pk=target.pk, warehouse=warehouse)
    if pack.sale_item_id or pack.disposition:
        raise ValueError("This package is closed. For a paid sale use Sales returns.")
    if (action == "returned" and pack.mode == "shelf") or (action == "unpacked" and pack.mode != "shelf"):
        raise ValueError("Choose the correct return method for the label.")
    expired = pack.expiry and pack.expiry < timezone.localdate()
    if expired and action not in ("written_off", "damaged") and not (pack.mode == "legacy" and action == "voided"):
        raise ValueError("Product expiry passed. Keep isolated for authorized write-off.")
    if action == "written_off" and not expired:
        raise ValueError("The product expiry date has not passed.")
    release(pack)
    if action in ("damaged", "written_off"):
        if not adjustment_allowed(request.user, workspace, "direct"):
            raise PermissionDenied
        if not pack.reserved:
            raise ValueError("Use inventory adjustment for legacy labels, then reconcile the sticker.")
        stock.post_movement(warehouse=warehouse, variant=pack.variant, batch=pack.batch, quantity=-pack.reserved,
                            movement_type=stock.Type.DAMAGED if action == "damaged" else stock.Type.EXPIRED,
                            user=request.user, reference_type="package", reference_id=pack.code, note=reason,
                            allow_negative=False, unit_cost=pack.variant.cost_price)
    if action == "reweighed":
        if pack.variant.prevent_repack or pack.mode == "legacy":
            raise ValueError("Reweighing is unavailable for this label.")
        level = levels(warehouse, pack.variant).filter(batch_id=pack.batch_id).first()
        if not level:
            raise ValueError("The source lot is unavailable.")
        pack.replacement = issue(warehouse, pack.variant, request.user, dict(
            mode=pack.mode, level=str(level.pk), gross=data.get("gross", ""), tare=data.get("tare"),
            rate=str(pack.variant.selling_price), expiry=str(pack.expiry) if pack.expiry else ""))
    pack.disposition, pack.reason = action, reason
    pack.closed_at, pack.closed_by = timezone.now(), request.user
    pack.save(update_fields=["disposition", "reason", "closed_at", "closed_by", "replacement"])
    return pack.replacement


def overdue_filter():
    return Q(deadline__lte=timezone.now()) | Q(expiry__lt=timezone.localdate())


def reservation_discrepancies(outstanding, warehouse, business):
    """Compare in base units per lot, including levels without an open sticker."""
    from django.db.models import Sum
    from apps.inventory.models import StockLevel
    from apps.inventory.selectors import matching_stock

    stock = StockLevel.objects.filter(matching_stock(), warehouse=warehouse, packed__gt=0,
        variant__in=business_variants(ProductVariant.objects.all(), business))
    fields = ("variant_id", "batch_id", "variant__sku", "batch__batch_number",
              "variant__product__base_unit__abbreviation")

    def balances(rows, field):
        return {tuple(key): qty for *key, qty in rows.order_by().values(*fields).annotate(
            total=Sum(field)).values_list(*fields, "total")}

    labels = balances(outstanding.filter(reserved__gt=0), "reserved")
    actual = balances(stock, "packed")
    return sorted([(key[2], key[3] or "—", labels.get(key, 0), actual.get(key, 0), key[4])
                   for key in labels.keys() | actual.keys() if labels.get(key) != actual.get(key)])


def station(request, workspace):
    store = get_object_or_404(tenant_stores(request.user, workspace_business=workspace.business_id),
                              pk=workspace.branch_id, business_entity_id=workspace.business_id)
    warehouses = store.warehouses.filter(is_active=True, is_default=True)
    if warehouses.count() != 1:
        raise PermissionDenied("Set up one default sales location for this branch.")
    warehouse = warehouses.get()
    products = catalogue(warehouse)
    from apps.core.store_inventory import adjustment_allowed
    from django.db.models import Sum
    from apps.inventory.models import StockLevel
    history = WeighedPackage.objects.filter(warehouse=warehouse, variant__in=business_variants(
        ProductVariant.objects.all(), workspace.business_id)).select_related(
        "batch", "operator", "closed_by", "replacement", "sale_item__sale__cashier",
        "variant__product__base_unit", "variant__product__selling_unit").order_by("-pk")
    overdue = overdue_filter()
    outstanding = history.filter(disposition="", sale_item=None)
    tab = request.GET.get("mode", "order")
    if tab == "repack":
        from .repacking import page
        return page(request, workspace, store, warehouse, products)
    if tab not in ("order", "shelf", "monitor"):
        raise PermissionDenied
    ctx = dict(workspace_revision=workspace.revision, location=warehouse, branch=store, mode=tab,
               overdue=outstanding.filter(overdue).count(), pending=outstanding.filter(mode="order").count(),
               shelf=outstanding.filter(mode="shelf").count(),
               can_write=adjustment_allowed(request.user, workspace, "direct"))
    code = request.GET.get("ticket")
    selected = request.GET.get("item", "")
    if request.method == "POST" and request.POST.get("action"):
        try:
            replacement = resolve(request, workspace, warehouse, history)
            if replacement:
                return redirect(f"{request.path}?mode={replacement.mode}&ticket={replacement.code}")
            return redirect(request.path + "?mode=monitor")
        except (ValueError, stock.StockError) as exc:
            ctx["error"] = str(exc)
    elif request.method == "POST":
        if not selected or code or tab == "monitor":
            raise PermissionDenied
        variant = get_object_or_404(products, pk=selected if re.fullmatch("[0-9]{1,18}", selected) else 0)
        try:
            pack = issue(warehouse, variant, request.user, dict(request.POST.dict(), mode=tab))
            return redirect(f"{request.path}?mode={tab}&ticket={pack.code}&run=1")
        except (ValueError, stock.StockError) as exc:
            ctx["error"] = str(exc)
    if code:
        pack = get_object_or_404(history, code=code)
        try:
            check_package(pack, warehouse, pack.variant)
            labels = [pack]
            if request.GET.get("run") and pack.run:
                labels = list(outstanding.filter(run=pack.run).exclude(overdue).order_by("pk"))
            for label in labels:
                label.svg = ean.svg(label.code)
            ctx.update(ticket=pack, labels=labels)
        except ValueError as exc:
            ctx["error"] = str(exc)
    if tab != "monitor":
        products = products.filter(pack_mode__in=["", tab])
    if selected:
        if not re.fullmatch("[0-9]{1,18}", selected):
            raise PermissionDenied
        variant = get_object_or_404(products, pk=selected)
        balances = StockLevel.objects.filter(warehouse=warehouse, variant=variant).aggregate(
            physical=Sum("quantity"), sealed=Sum("packed"))
        balances["bulk"] = stock.available_for_sale(variant, warehouse)
        ctx.update(item=variant, lots=levels(warehouse, variant), **balances)
    term = request.GET.get("q", "").strip()[:80]
    category = request.GET.get("category", "")
    ctx["categories"] = products.order_by("product__category__name").values_list(
        "product__category_id", "product__category__name").distinct()
    if category.isascii() and category.isdigit() and len(category) <= 18:
        products = products.filter(product__category_id=int(category))
    if term:
        products = products.filter(Q(product__name__icontains=term) | Q(name__icontains=term)
                                   | Q(sku__icontains=term) | Q(scale_plu=term))
    status = request.GET.get("status", "")
    choices = {"pending": "Orders to reconcile", "shelf": "Available on shelf", "expired": "Expired / overdue",
               "issued": "All outstanding", "sold": "Sold", "returned": "Returned", "voided": "Voided",
               "unpacked": "Unpacked", "damaged": "Damaged", "written_off": "Written off", "reweighed": "Reweighed"}
    closing = outstanding.filter(Q(mode__in=["order", "legacy"]) | overdue)
    if tab == "monitor":
        ctx.update(discrepancies=reservation_discrepancies(outstanding, warehouse, workspace.business_id),
                   closing_count=closing.count(), valid_shelf=outstanding.filter(mode="shelf").exclude(overdue).count())
    choices["closing"] = "Review at close"
    if status == "closing":
        history = closing
    elif status == "pending":
        history = outstanding.filter(mode="order")
    elif status == "expired":
        history = outstanding.filter(overdue)
    elif status == "shelf":
        history = outstanding.filter(mode="shelf").exclude(overdue)
    elif status == "issued":
        history = outstanding
    elif status == "sold":
        history = history.filter(sale_item__isnull=False)
    elif status in choices:
        history = history.filter(disposition=status)
    search = request.GET.get("find", "").strip()[:80]
    if search:
        history = history.filter(Q(code=search) | Q(name__icontains=search) |
                                 Q(batch__batch_number__icontains=search) | Q(variant__sku__icontains=search))
    ctx.update(q=term, category=category, find=search, status=status, choices=choices,
               cards=Paginator(products.order_by("product__name", "pk"), 12).get_page(request.GET.get("p")),
               history=Paginator(history, 10).get_page(request.GET.get("h")))
    return render(request, "sales/weighing.html", ctx)
