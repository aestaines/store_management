"""Branch-specific counter labels. Only checkout consumes a package."""
import re
import secrets
from decimal import Decimal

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
    return rows.order_by(F("batch__expiry_date").asc(nulls_last=True), "pk")


def check_package(pack, warehouse, variant, *, lock=False):
    if (not pack or pack.sale_item_id or pack.warehouse_id != warehouse.pk
            or pack.variant_id != variant.pk or variant.measure_mode != "weight"
            or pack.rate != variant.selling_price or not variant.is_active or not variant.product.is_active):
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
            or (level.batch and level.batch.expiry_date != pack.expiry)):
        raise ValueError("Insufficient stock or batch unavailable. Check the package and expiry.")
    return base


def barcode(business):
    # Avoid both static codes and configured variable-weight prefixes.
    for _ in range(12):
        digits = "2" + f"{secrets.randbelow(10**11):011d}"
        code = digits + ean.check_digit(digits)
        if not (WeighedPackage.objects.filter(code=code).exists()
                or ProductBarcode.objects.filter(business_key=business, code=code).exists()
                or ProductVariant.objects.filter(business_key=business).filter(
                    Q(sku=code) | Q(scale_prefix=code[:2], scale_plu=code[2:7])).exists()):
            return code
    raise ValueError("Could not assign a barcode. Try again.")


def issue(warehouse, variant, user, data):
    gross, tare = data.get("gross", ""), data.get("tare") or "0"
    if not re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,3})?", gross) or not re.fullmatch(r"[0-9]{1,8}", tare):
        raise ValueError("Enter gross kg to three decimal places and tare in whole grams.")
    grams = int(Decimal(gross) * 1000)
    if grams <= int(tare):
        raise ValueError("Gross weight must exceed tare.")
    row = next((r for r in levels(warehouse, variant) if str(r.pk) == data.get("level")), None)
    if not row or data.get("rate") != str(variant.selling_price):
        raise ValueError("Stock or price changed. Select the lot again.")
    pack = WeighedPackage(warehouse=warehouse, variant=variant, operator=user,
                          batch=row.batch, expiry=row.batch.expiry_date if row.batch else None,
                          name=variant.display_name, rate=variant.selling_price, gross_g=grams, tare_g=int(tare))
    base = check_package(pack, warehouse, variant)
    if pack.amount <= 0 or base > stock.available_for_sale(variant, warehouse):
        raise ValueError("Check net weight and available stock after reservations.")
    pack.code = barcode(warehouse.store.business_entity_id)
    pack.save()
    return pack


def station(request, workspace):
    store = get_object_or_404(tenant_stores(request.user, workspace_business=workspace.business_id),
                              pk=workspace.branch_id, business_entity_id=workspace.business_id)
    warehouses = store.warehouses.filter(is_active=True, is_default=True)
    if warehouses.count() != 1:
        raise PermissionDenied("Set up one default sales location for this branch.")
    warehouse = warehouses.get()
    products = catalogue(warehouse)
    history = WeighedPackage.objects.filter(warehouse=warehouse, variant__in=products).select_related(
        "batch", "operator", "variant__product").order_by("-pk")
    ctx = dict(workspace_revision=workspace.revision, location=warehouse, branch=store)
    code = request.GET.get("ticket")
    if code:
        pack = get_object_or_404(history, code=code)
        try:
            check_package(pack, warehouse, pack.variant)
            ctx.update(ticket=pack, svg=ean.svg(pack.code))
        except ValueError as exc:
            ctx["error"] = str(exc)
    selected = request.GET.get("item", "")
    if selected:
        if not re.fullmatch("[0-9]{1,18}", selected):
            raise PermissionDenied
        variant = get_object_or_404(products, pk=selected)
        ctx.update(item=variant, lots=levels(warehouse, variant))
    if request.method == "POST":
        if not selected or code:
            raise PermissionDenied
        try:
            pack = issue(warehouse, variant, request.user, request.POST)
            return redirect(f"{request.path}?ticket={pack.code}")
        except ValueError as exc:
            ctx["error"] = str(exc)
    term = request.GET.get("q", "").strip()[:80]
    category = request.GET.get("category", "")
    ctx["categories"] = products.order_by("product__category__name").values_list(
        "product__category_id", "product__category__name").distinct()
    if category.isascii() and category.isdigit() and len(category) <= 18:
        products = products.filter(product__category_id=int(category))
    if term:
        products = products.filter(Q(product__name__icontains=term) | Q(name__icontains=term)
                                   | Q(sku__icontains=term) | Q(scale_plu=term))
    ctx.update(q=term, category=category,
               cards=Paginator(products.order_by("product__name", "pk"), 12).get_page(request.GET.get("p")),
               history=Paginator(history, 10).get_page(request.GET.get("h")))
    return render(request, "sales/weighing.html", ctx)
