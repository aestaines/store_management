import datetime as dt
from decimal import Decimal

from django.contrib import messages
from django.db.models import Count, F, Prefetch, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.audit_logs import services as audit
from apps.core.crud import (apply_search, delete_with_audit, model_form_view, render_list, save_form_with_audit)
from apps.core.decorators import access_any, access_required
from apps.core.exporting import export_response
from apps.core.tables import Column, choice_filter

from . import ean, importer
from .forms import (BRAND_FIELDS, BarcodeForm, BrandForm, CATEGORY_FIELDS, CategoryForm, ConversionForm,
                    ImportForm, PRODUCT_FIELDS, ProductForm, SUBCATEGORY_FIELDS, SubcategoryForm, UNIT_FIELDS,
                    UnitForm, VariantForm)
from .models import (Brand, Category, Product, ProductBarcode, ProductVariant, Subcategory, UnitConversion,
                     UnitOfMeasurement)
from .services import ConversionError, conversion_factor, missing_conversions, search_variants

Action = audit.Action
VIEW, MANAGE = "accounts.view_products", "accounts.manage_products"


def _can_manage(request):
    return request.user.has_perm(MANAGE)


def _edit_actions(base, *, toggle=True, delete=True):
    actions = [{"label": "Edit", "url": f"catalog:{base}_edit", "icon": "fa-pen", "perm": MANAGE}]
    if toggle:
        actions.append({"label": "Activate / deactivate", "url": f"catalog:{base}_toggle", "icon": "fa-toggle-on",
                        "post": True, "perm": MANAGE, "confirm": "Change the active status of this item?"})
    if delete:
        actions.append({"label": "Delete", "url": f"catalog:{base}_delete", "icon": "fa-trash", "post": True,
                        "perm": MANAGE, "class": "btn-outline-danger", "confirm": "Delete this item permanently?"})
    return actions


# ================================================================== categories
@access_required(VIEW)
def category_list(request):
    qs = Category.objects.annotate(sub_count=Count("subcategories", distinct=True),
                                   product_count=Count("products", distinct=True))
    qs = apply_search(qs, request.GET.get("q"), ["name", "code", "description"])
    status = request.GET.get("status")
    if status in ("active", "inactive"):
        qs = qs.filter(is_active=(status == "active"))
    return render_list(
        request, qs, title="Categories", icon="fa-tags", search_placeholder="Search categories",
        create_url=reverse("catalog:category_create") if _can_manage(request) else None, create_label="Add category",
        filters=[choice_filter(request, "status", "Any status", [("active", "Active"), ("inactive", "Inactive")])],
        columns=[Column("Name", "name"), Column("Code", "code", "badge"), Column("Subcategories", "sub_count", align="end"),
                 Column("Products", "product_count", align="end"), Column("Status", "is_active", "bool")],
        actions=_edit_actions("category"), empty_text="No categories yet. Run: python manage.py seed_categories",
    )


@access_required(MANAGE)
def category_create(request):
    return model_form_view(request, CategoryForm, None, module="catalog", fields=CATEGORY_FIELDS, label="Category",
                           success_url=reverse("catalog:category_list"), title="Add category",
                           back_url=reverse("catalog:category_list"))


@access_required(MANAGE)
def category_edit(request, pk):
    obj = get_object_or_404(Category, pk=pk)
    return model_form_view(request, CategoryForm, obj, module="catalog", fields=CATEGORY_FIELDS, label="Category",
                           success_url=reverse("catalog:category_list"), title=f"Edit category: {obj.name}",
                           back_url=reverse("catalog:category_list"))


@access_required(MANAGE)
@require_POST
def category_toggle(request, pk):
    return _toggle(request, get_object_or_404(Category, pk=pk), "category_list")


@access_required(MANAGE)
@require_POST
def category_delete(request, pk):
    delete_with_audit(request, get_object_or_404(Category, pk=pk), module="catalog", label="Category", fields=CATEGORY_FIELDS)
    return redirect("catalog:category_list")


def _toggle(request, obj, redirect_name):
    old = {"is_active": obj.is_active}
    obj.is_active = not obj.is_active
    obj.save(update_fields=["is_active", "updated_at"])
    audit.record(Action.UPDATE, "catalog", request=request, instance=obj, old=old, new={"is_active": obj.is_active},
                 message=f"'{obj}' {'activated' if obj.is_active else 'deactivated'}")
    messages.success(request, f"'{obj}' is now {'active' if obj.is_active else 'inactive'}.")
    return redirect(f"catalog:{redirect_name}")


# ================================================================== subcategories
@access_required(VIEW)
def subcategory_list(request):
    qs = Subcategory.objects.select_related("category").annotate(product_count=Count("products", distinct=True))
    qs = apply_search(qs, request.GET.get("q"), ["name", "category__name"])
    if request.GET.get("category"):
        qs = qs.filter(category_id=request.GET["category"])
    return render_list(
        request, qs, title="Subcategories", icon="fa-tag", search_placeholder="Search subcategories",
        create_url=reverse("catalog:subcategory_create") if _can_manage(request) else None, create_label="Add subcategory",
        filters=[choice_filter(request, "category", "All categories", Category.objects.values_list("pk", "name"))],
        columns=[Column("Subcategory", "name"), Column("Category", "category.name"),
                 Column("Products", "product_count", align="end"), Column("Status", "is_active", "bool")],
        actions=_edit_actions("subcategory"), per_page=50,
        empty_text="No subcategories yet. Run: python manage.py seed_subcategories",
    )


@access_required(MANAGE)
def subcategory_create(request):
    initial = {"category": request.GET["category"]} if request.GET.get("category") else {}
    return model_form_view(request, SubcategoryForm, None, module="catalog", fields=SUBCATEGORY_FIELDS,
                           label="Subcategory", success_url=reverse("catalog:subcategory_list"),
                           title="Add subcategory", back_url=reverse("catalog:subcategory_list"), initial=initial)


@access_required(MANAGE)
def subcategory_edit(request, pk):
    obj = get_object_or_404(Subcategory, pk=pk)
    return model_form_view(request, SubcategoryForm, obj, module="catalog", fields=SUBCATEGORY_FIELDS,
                           label="Subcategory", success_url=reverse("catalog:subcategory_list"),
                           title=f"Edit subcategory: {obj.name}", back_url=reverse("catalog:subcategory_list"))


@access_required(MANAGE)
@require_POST
def subcategory_toggle(request, pk):
    return _toggle(request, get_object_or_404(Subcategory, pk=pk), "subcategory_list")


@access_required(MANAGE)
@require_POST
def subcategory_delete(request, pk):
    delete_with_audit(request, get_object_or_404(Subcategory, pk=pk), module="catalog", label="Subcategory", fields=SUBCATEGORY_FIELDS)
    return redirect("catalog:subcategory_list")


# ================================================================== brands
@access_required(VIEW)
def brand_list(request):
    qs = Brand.objects.annotate(product_count=Count("products", distinct=True))
    qs = apply_search(qs, request.GET.get("q"), ["name", "description"])
    status = request.GET.get("status")
    if status in ("active", "inactive"):
        qs = qs.filter(is_active=(status == "active"))
    return render_list(
        request, qs, title="Brands", icon="fa-copyright", search_placeholder="Search brands",
        create_url=reverse("catalog:brand_create") if _can_manage(request) else None, create_label="Add brand",
        filters=[choice_filter(request, "status", "Any status", [("active", "Active"), ("inactive", "Inactive")])],
        columns=[Column("Brand", "name"), Column("Description", "description"),
                 Column("Products", "product_count", align="end"), Column("Status", "is_active", "bool")],
        actions=_edit_actions("brand", toggle=False), per_page=50, empty_text="No brands yet.",
    )


@access_required(MANAGE)
def brand_create(request):
    return model_form_view(request, BrandForm, None, module="catalog", fields=BRAND_FIELDS, label="Brand",
                           success_url=reverse("catalog:brand_list"), title="Add brand", back_url=reverse("catalog:brand_list"))


@access_required(MANAGE)
def brand_edit(request, pk):
    obj = get_object_or_404(Brand, pk=pk)
    return model_form_view(request, BrandForm, obj, module="catalog", fields=BRAND_FIELDS, label="Brand",
                           success_url=reverse("catalog:brand_list"), title=f"Edit brand: {obj.name}",
                           back_url=reverse("catalog:brand_list"))


@access_required(MANAGE)
@require_POST
def brand_delete(request, pk):
    delete_with_audit(request, get_object_or_404(Brand, pk=pk), module="catalog", label="Brand", fields=BRAND_FIELDS)
    return redirect("catalog:brand_list")


# ================================================================== units and conversions
@access_required(VIEW)
def unit_list(request):
    return render(request, "catalog/unit_list.html", {
        "units": UnitOfMeasurement.objects.all(),
        "conversions": UnitConversion.objects.filter(product__isnull=True).select_related("from_unit", "to_unit"),
        "can_manage": _can_manage(request),
    })


@access_required(MANAGE)
def unit_create(request):
    return model_form_view(request, UnitForm, None, module="catalog", fields=UNIT_FIELDS, label="Unit",
                           success_url=reverse("catalog:unit_list"), title="Add unit of measurement",
                           back_url=reverse("catalog:unit_list"))


@access_required(MANAGE)
def unit_edit(request, pk):
    obj = get_object_or_404(UnitOfMeasurement, pk=pk)
    return model_form_view(request, UnitForm, obj, module="catalog", fields=UNIT_FIELDS, label="Unit",
                           success_url=reverse("catalog:unit_list"), title=f"Edit unit: {obj.name}",
                           back_url=reverse("catalog:unit_list"))


@access_required(MANAGE)
@require_POST
def unit_delete(request, pk):
    delete_with_audit(request, get_object_or_404(UnitOfMeasurement, pk=pk), module="catalog", label="Unit", fields=UNIT_FIELDS)
    return redirect("catalog:unit_list")


def _save_conversion(request, product):
    form = ConversionForm(request.POST or None, product=product)
    back = reverse("catalog:product_detail", args=[product.pk]) if product else reverse("catalog:unit_list")
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        audit.record(Action.CREATE, "catalog", request=request, instance=obj, new={"conversion": str(obj)},
                     message="Unit conversion added")
        messages.success(request, f"Added: {obj}")
        return redirect(back)
    return render(request, "form_page.html", {
        "form": form, "back_url": back, "submit_label": "Add conversion",
        "title": f"Add unit conversion for {product.name}" if product else "Add unit conversion",
        "subtitle": "Only units that are related by a conversion can be converted. Conversions chain automatically "
                    "(kg to g and g to mg also gives kg to mg).",
    })


@access_required(MANAGE)
def conversion_create(request):
    return _save_conversion(request, None)


@access_required(MANAGE)
def product_conversion_create(request, pk):
    return _save_conversion(request, get_object_or_404(Product, pk=pk))


@access_required(MANAGE)
@require_POST
def conversion_delete(request, pk):
    conv = get_object_or_404(UnitConversion, pk=pk)
    back = reverse("catalog:product_detail", args=[conv.product_id]) if conv.product_id else reverse("catalog:unit_list")
    text = str(conv)
    audit.record(Action.DELETE, "catalog", request=request, instance=conv, old={"conversion": text},
                 message="Unit conversion deleted")
    conv.delete()
    messages.success(request, f"Deleted: {text}")
    return redirect(back)


# ================================================================== products
def _product_queryset():
    from apps.inventory.selectors import product_stock_total

    return (Product.objects.select_related("category", "subcategory", "brand", "base_unit")
            .prefetch_related(Prefetch("variants", queryset=ProductVariant.objects.filter(is_default=True),
                                       to_attr="prefetched_default"))
            .annotate(stock_total=product_stock_total()))


@access_required(VIEW)
def product_list(request):
    qs = _product_queryset()
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(name__icontains=q) | Q(brand__name__icontains=q)
            | Q(pk__in=ProductVariant.objects.filter(
                Q(sku__icontains=q) | Q(barcodes__code__icontains=q)).values("product_id"))
        )
    if request.GET.get("category"):
        qs = qs.filter(category_id=request.GET["category"])
    if request.GET.get("brand"):
        qs = qs.filter(brand_id=request.GET["brand"])
    status = request.GET.get("status", "active")
    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "archived":
        qs = qs.filter(is_active=False)
    stock = request.GET.get("stock")
    if stock == "in":
        qs = qs.filter(stock_total__gt=0)
    elif stock == "low":
        qs = qs.filter(stock_total__gt=0, stock_total__lte=F("reorder_level"))
    elif stock == "out":
        qs = qs.filter(stock_total__lte=0)
    columns = [Column("SKU", "default_variant.sku", "badge"), Column("Product", "name", "link", link="catalog:product_detail"),
               Column("Category", "category.name"), Column("Brand", "brand.name"),
               Column("Price", "default_variant.selling_price", "money", "end")]
    if request.user.has_perm("accounts.view_cost_price"):
        columns.append(Column("Cost", "default_variant.cost_price", "money", "end"))
    columns += [Column("Stock", "stock_total", "qty", "end", suffix="base_unit.abbreviation"), Column("Status", "is_active", "bool")]
    manage = _can_manage(request)
    return render_list(
        request, qs.order_by("name"), title="Products", icon="fa-box-open",
        search_placeholder="Search name, SKU, barcode or brand",
        create_url=reverse("catalog:product_create") if manage else None, create_label="Add product",
        toolbar=([{"url": "catalog:product_import", "icon": "fa-file-import", "label": "Import"},
                  {"url": "catalog:product_export", "icon": "fa-file-export", "label": "Export CSV", "query": "?format=csv"},
                  {"url": "catalog:product_export", "icon": "fa-file-excel", "label": "Export Excel", "query": "?format=xlsx"}]
                 if manage else []),
        filters=[
            choice_filter(request, "category", "All categories", Category.objects.values_list("pk", "name")),
            choice_filter(request, "brand", "All brands", Brand.objects.values_list("pk", "name")),
            {"name": "stock", "label": "Any stock level", "selected": stock or "",
             "options": [("in", "In stock"), ("low", "Low stock"), ("out", "Out of stock")]},
            {"name": "status", "label": "Active only", "selected": request.GET.get("status", ""),
             "options": [("archived", "Archived"), ("all", "All products")]},
        ],
        columns=columns, actions=[
            {"label": "View", "url": "catalog:product_detail", "icon": "fa-eye"},
            {"label": "Edit", "url": "catalog:product_edit", "icon": "fa-pen", "perm": MANAGE},
        ],
        empty_text="No products match. Run: python manage.py seed_products for sample data.",
    )


def _price_snapshot(variant):
    if variant is None:
        return {}
    return {"selling_price": variant.selling_price, "wholesale_price": variant.wholesale_price,
            "cost_price": variant.cost_price}


def _product_form(request, product):
    old = audit.snapshot(product, PRODUCT_FIELDS) if product else {}
    old_prices = _price_snapshot(product.default_variant) if product else {}
    form = ProductForm(request.POST or None, request.FILES or None, instance=product, user=request.user)
    if request.method == "POST" and form.is_valid():
        saved = save_form_with_audit(request, form, module="catalog", fields=PRODUCT_FIELDS, old=old, label="Product")
        new_prices = _price_snapshot(form.variant)
        if old_prices:
            o, n = audit.changed_fields(old_prices, new_prices)
            if n:
                audit.record(Action.PRICE_CHANGE, "catalog", request=request, instance=saved, old=o, new=n,
                             message=f"Price changed for {saved.name}")
        messages.success(request, f"Product '{saved.name}' was saved (SKU {form.variant.sku}).")
        for unit in missing_conversions(saved):
            messages.warning(request, f"Add a conversion between {unit.abbreviation} and "
                                      f"{saved.base_unit.abbreviation} for this product before using {unit.abbreviation}.")
        return redirect("catalog:product_detail", pk=saved.pk)
    return render(request, "form_page.html", {
        "form": form, "back_url": reverse("catalog:product_detail", args=[product.pk]) if product else reverse("catalog:product_list"),
        "title": f"Edit product: {product.name}" if product else "Add product",
        "subtitle": "Stock is counted in the base unit. Prices are per selling unit; cost is per base unit.",
    })


@access_required(MANAGE)
def product_create(request):
    return _product_form(request, None)


@access_required(MANAGE)
def product_edit(request, pk):
    return _product_form(request, get_object_or_404(Product, pk=pk))


@access_required(MANAGE)
@require_POST
def product_toggle(request, pk):
    product = get_object_or_404(Product, pk=pk)
    old = {"is_active": product.is_active}
    product.is_active = not product.is_active
    product.save(update_fields=["is_active", "updated_at"])
    product.variants.filter(is_default=True).update(is_active=product.is_active)
    audit.record(Action.UPDATE, "catalog", request=request, instance=product, old=old,
                 new={"is_active": product.is_active}, message=f"Product '{product.name}' {'restored' if product.is_active else 'archived'}")
    messages.success(request, f"'{product.name}' was {'restored' if product.is_active else 'archived'}.")
    return redirect("catalog:product_detail", pk=pk)


@access_required(VIEW)
def product_detail(request, pk):
    from apps.inventory.selectors import product_stock_rows, recent_movements

    product = get_object_or_404(Product.objects.select_related("category", "subcategory", "brand", "base_unit",
                                                               "purchase_unit", "selling_unit"), pk=pk)
    variants = product.variants.prefetch_related("barcodes")
    return render(request, "catalog/product_detail.html", {
        "product": product, "variants": variants,
        "conversions": product.unit_conversions.select_related("from_unit", "to_unit"),
        "stock_rows": product_stock_rows(product), "movements": recent_movements(product),
        "can_manage": _can_manage(request), "can_cost": request.user.has_perm("accounts.view_cost_price"),
        "can_inventory": request.user.has_perm("accounts.view_inventory"),
    })


# ================================================================== variants and barcodes
@access_required(MANAGE)
def variant_create(request, pk):
    product = get_object_or_404(Product, pk=pk)
    form = VariantForm(request.POST or None, request.FILES or None, product=product, user=request.user,
                       initial={"selling_price": product.default_variant.selling_price if product.default_variant else 0})
    if request.method == "POST" and form.is_valid():
        variant = form.save()
        audit.record(Action.CREATE, "catalog", request=request, instance=variant,
                     new=audit.snapshot(variant, ["name", "sku", "selling_price"]), message="Variant created")
        messages.success(request, f"Variant '{variant.name}' added (SKU {variant.sku}).")
        return redirect("catalog:product_detail", pk=product.pk)
    return render(request, "form_page.html", {
        "form": form, "title": f"Add variant to {product.name}", "submit_label": "Add variant",
        "back_url": reverse("catalog:product_detail", args=[product.pk]),
        "subtitle": "Each variant has its own SKU, barcode, price and stock (for example 250ml, 500ml, 1L).",
    })


@access_required(MANAGE)
def variant_edit(request, pk):
    variant = get_object_or_404(ProductVariant.objects.select_related("product"), pk=pk)
    old_prices = _price_snapshot(variant)
    form = VariantForm(request.POST or None, request.FILES or None, instance=variant, product=variant.product, user=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        o, n = audit.changed_fields(old_prices, _price_snapshot(variant))
        if n:
            audit.record(Action.PRICE_CHANGE, "catalog", request=request, instance=variant, old=o, new=n,
                         message=f"Price changed for {variant.display_name}")
        messages.success(request, "Variant saved.")
        return redirect("catalog:product_detail", pk=variant.product_id)
    return render(request, "form_page.html", {
        "form": form, "title": f"Edit variant: {variant.display_name}",
        "back_url": reverse("catalog:product_detail", args=[variant.product_id]),
    })


@access_required(MANAGE)
@require_POST
def variant_toggle(request, pk):
    variant = get_object_or_404(ProductVariant, pk=pk)
    if variant.is_default:
        messages.error(request, "The default variant follows the product. Archive the product instead.")
    else:
        variant.is_active = not variant.is_active
        variant.save(update_fields=["is_active", "updated_at"])
        messages.success(request, f"Variant '{variant.name}' is now {'active' if variant.is_active else 'inactive'}.")
    return redirect("catalog:product_detail", pk=variant.product_id)


@access_required(MANAGE)
def barcode_create(request, pk):
    variant = get_object_or_404(ProductVariant.objects.select_related("product"), pk=pk)
    form = BarcodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        barcode = form.save(commit=False)
        barcode.variant = variant
        barcode.is_primary = not variant.barcodes.exists()
        barcode.save()
        audit.record(Action.CREATE, "catalog", request=request, instance=barcode, new={"code": barcode.code},
                     message=f"Barcode added to {variant.display_name}")
        messages.success(request, f"Barcode {barcode.code} added.")
        return redirect("catalog:product_detail", pk=variant.product_id)
    return render(request, "form_page.html", {
        "form": form, "title": f"Add barcode: {variant.display_name}", "submit_label": "Add barcode",
        "back_url": reverse("catalog:product_detail", args=[variant.product_id]),
        "subtitle": "A variant can have several barcodes (for example different packs of the same item).",
    })


@access_required(MANAGE)
@require_POST
def barcode_delete(request, pk):
    barcode = get_object_or_404(ProductBarcode.objects.select_related("variant"), pk=pk)
    product_id, variant, was_primary = barcode.variant.product_id, barcode.variant, barcode.is_primary
    audit.record(Action.DELETE, "catalog", request=request, instance=barcode, old={"code": barcode.code},
                 message="Barcode removed")
    barcode.delete()
    if was_primary:
        nxt = variant.barcodes.first()
        if nxt:
            nxt.is_primary = True
            nxt.save(update_fields=["is_primary", "updated_at"])
    messages.success(request, "Barcode removed.")
    return redirect("catalog:product_detail", pk=product_id)


@access_required(VIEW)
def variant_label(request, pk):
    variant = get_object_or_404(ProductVariant.objects.select_related("product"), pk=pk)
    code = variant.primary_barcode
    try:
        copies = max(1, min(60, int(request.GET.get("copies", 12))))
    except ValueError:
        copies = 12
    image = ean.svg(code) if ean.is_valid_ean13(code) else ""
    return render(request, "catalog/label.html", {
        "variant": variant, "code": code, "barcode_svg": image, "copies": range(copies), "copy_count": copies,
    })


# ================================================================== import / export
@access_required(MANAGE)
def product_import(request):
    form = ImportForm(request.POST or None, request.FILES or None)
    result = None
    if request.method == "POST" and form.is_valid():
        result = importer.import_products(form.cleaned_data["file"])
        if result.ok:
            audit.record(Action.CREATE, "catalog", request=request,
                         new={"created": result.created, "updated": result.updated},
                         message=f"Product import: {result.created} created, {result.updated} updated")
            messages.success(request, f"Import complete: {result.created} created, {result.updated} updated.")
            return redirect("catalog:product_list")
    return render(request, "catalog/product_import.html", {"form": form, "result": result, "columns": importer.COLUMNS})


@access_required(MANAGE)
def product_import_template(request):
    sample = [
        ["", "", "Sample Instant Noodles", "Chicken flavour", "Noodles & Pasta", "Instant Noodles", "Sample Brand",
         "pcs", "box", "pcs", "vat", "8.50", "11.00", "10.00", "20", "50", "no", "yes"],
    ]
    return export_response("csv", "product_import_template", importer.COLUMNS, sample)


@access_required(MANAGE)
def product_export(request):
    headers, rows = importer.export_rows()
    fmt = "xlsx" if request.GET.get("format") == "xlsx" else "csv"
    return export_response(fmt, "products", headers, rows, sheet_title="Products")


# ================================================================== JSON search (used by line editors)
@access_any("accounts.manage_purchases", "accounts.manage_inventory", "accounts.receive_stock",
            "accounts.use_pos", "accounts.manage_sales_returns")
def api_variant_search(request):
    unit_kind = request.GET.get("unit", "base")
    results = []
    for v in search_variants(request.GET.get("q", ""), limit=12):
        p = v.product
        unit = {"purchase": p.unit_for_purchase, "selling": p.unit_for_sale}.get(unit_kind, p.base_unit)
        try:
            factor = conversion_factor(unit, p.base_unit, p)  # base units in one `unit`
        except ConversionError:
            factor = Decimal("1")
        results.append({
            "id": v.pk, "name": v.display_name, "sku": v.sku, "barcode": v.primary_barcode,
            "unit": unit.abbreviation, "unit_id": unit.pk, "allow_decimal": unit.allow_decimal,
            "cost": str((v.cost_price * factor).quantize(Decimal("0.0001"))) if request.user.has_perm("accounts.view_cost_price") else "0",
            "track_batches": p.track_batches, "track_expiry": p.track_expiry,
        })
    return JsonResponse({"results": results})
