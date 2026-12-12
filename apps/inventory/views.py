import datetime as dt
from decimal import Decimal

from django.contrib import messages
from django.db.models import Case, Count, DecimalField, ExpressionWrapper, F, Q, Value, When, CharField
from django.shortcuts import get_object_or_404, redirect, render
from django.http import HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.catalog.models import Category, ProductBarcode, ProductVariant
from apps.core.crud import render_list
from apps.core.decorators import access_required
from apps.core.scope import scope_store, scoped_store_id
from apps.core.tables import Column, choice_filter
from apps.core.utils import day_start, decimal_or_error, next_day_start, parse_date, parse_lines, paginate
from apps.core.exporting import export_response
from apps.stores.models import Warehouse, Store
from apps.stores.selectors import get_active_store

from . import services
from .forms import AdjustForm, CountForm, TransferForm
from .models import StockCount, StockCountItem, StockMovement, StockTransfer
from .selectors import (allowed_warehouses, expiring_levels, inventory_valuation, variant_stock_total)
from .services import StockError

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

VIEW, MANAGE = "accounts.view_inventory", "accounts.manage_inventory"


# ================================================================== overview
@access_required(VIEW)
def overview(request):
    
    allowed_stores = Store.objects.filter(is_active=True)
    user_store_id = scoped_store_id(request.user)
    
    if user_store_id:
        allowed_stores = allowed_stores.filter(pk=user_store_id)
        
    store_id = request.GET.get("store") or None
    
    if store_id and not allowed_stores.filter(pk=store_id).exists():
       store_id = None
    
    allowed = allowed_warehouses(request.user)
    
    if store_id:
        allowed = allowed.filter(store_id=store_id)
    else:
        allowed = allowed.none()
    
    wh_id = request.GET.get("warehouse") or None
    
    if wh_id and not allowed.filter(pk=wh_id).exists():
        wh_id = None
        
    effective_store_id = store_id or scoped_store_id(request.user)


    qs = (ProductVariant.objects.filter(
            is_active=True, 
            product__is_active=True
        )
          .select_related("product", "product__category", "product__base_unit")
          .annotate(qty=variant_stock_total(wh_id, store_id=effective_store_id))
          .annotate(state=Case(When(qty__lte=0, then=Value("Out of stock")),
                               When(qty__lte=F("product__reorder_level"), then=Value("Low")),
                               default=Value("OK"), output_field=CharField()),
                    value=ExpressionWrapper(F("qty") * F("cost_price"), output_field=DecimalField(max_digits=26, decimal_places=7))))
    
    
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(product__name__icontains=q) | Q(sku__icontains=q)
                       | Q(pk__in=ProductBarcode.objects.filter(code__icontains=q).values("variant_id")))
    if request.GET.get("category"):
        qs = qs.filter(product__category_id=request.GET["category"])
    level = request.GET.get("level")
    if level == "low":
        qs = qs.filter(qty__gt=0, qty__lte=F("product__reorder_level"))
    elif level == "out":
        qs = qs.filter(qty__lte=0)
    elif level == "in":
        qs = qs.filter(qty__gt=0)
    columns = [
        Column("SKU", "sku", "badge"), 
        Column("Product", "display_name"), Column("Category", "product.category.name"),
        Column("In stock", "qty", "qty", "end", suffix="product.base_unit.abbreviation"),
        Column("Reorder at", "product.reorder_level", "qty", "end"), 
        Column("Level", "state", "badge")
    ]
    summary = []
    if request.user.has_perm("accounts.view_cost_price"):
        columns.insert(5, Column("Value (cost)", "value", "money", "end"))
        # store = get_active_store(request.user)
        store = (
            Store.objects.filter(pk=store_id).first()
            if store_id else get_active_store(request.user)
        )
        symbol = store.currency_symbol if store else "₱"
        total = inventory_valuation(store_id=effective_store_id, warehouse_id=wh_id)
        summary.append(("Stock value at cost", f"{symbol}{total:,.2f}"))
    
    filters = [
            {
                "name": "store",
                "label": "Select store",
                "selected": store_id or "",
                "options": allowed_stores.values_list("pk", "name"),
                "auto_submit": True,
            },
            {
                "name": "warehouse",
                "label": "All warehouses",
                "selected": wh_id or "",
                "options": allowed.values_list("pk", "name"),
                "auto_submit": True,
            },
            choice_filter(
                request,
                "category",
                "All categories",
                Category.objects.values_list("pk", "name")
            ),
            {
                "name": "level",
                "label": "Any level",
                "selected": level or "",
                "options": [
                    ("in", "In stock"),
                    ("low", "Low stock"),
                    ("out", "Out of stock")
                ]
            }
    ]

    return render_list(
        request, 
        qs.order_by("product__name", "name"), 
        title="Stock overview", 
        icon="fa-boxes-stacked", 
        per_page=30,
        search_placeholder="Search name, SKU or barcode", 
        summary=summary,
        toolbar=[
            {
                "url": "inventory:movement_list", 
                "icon": "fa-arrow-right-arrow-left", 
                "label": "Movements"
            },
            {
                "url": "inventory:expiry", 
                "icon": "fa-hourglass-half", 
                "label": "Expiry"
            }
        ],
        create_url=reverse("inventory:adjust") if request.user.has_perm(MANAGE) else None, create_label="Adjust stock",
        filters=filters,
        # filters=[choice_filter(request, "store", "All Store", Store.objects.values_list("pk", "name")),
        #          choice_filter(request, "warehouse", "All locations", filtered_warehouses),
        #          choice_filter(request, "category", "All categories", Category.objects.values_list("pk", "name")),
        #          {"name": "level", "label": "Any level", "selected": level or "",
        #           "options": [("in", "In stock"), ("low", "Low stock"), ("out", "Out of stock")]}],
        columns=columns, 
        empty_text="No stock records match.",
    )


# ================================================================== movements
@access_required(VIEW)
def movement_list(request):
    stores = Store.objects.filter(is_active=True)

    user_store_id = scoped_store_id(request.user)
    if user_store_id:
        stores = stores.filter(pk=user_store_id)
        
    store_id = request.GET.get("store") or None
    if store_id and not stores.filter(pk=store_id).exists():
        store_id = None
    
    warehouses = allowed_warehouses(request.user)
    
    if store_id:
        warehouses = warehouses.filter(store_id=store_id)
    elif user_store_id:
        warehouses = warehouses.filter(store_id=user_store_id)
    else:
        warehouses = warehouses.none()
    
    warehouse_id = request.GET.get("warehouse") or None
    
    if warehouse_id and not warehouses.filter(pk=warehouse_id).exists():
        warehouse_id = None
        
    qs = StockMovement.objects.select_related(
        "warehouse",
        "warehouse__store",
        "variant",
        "variant__product",
        "variant__product__base_unit",
        "created_by",
    )
    qs = scope_store(qs, request.user, "warehouse__store")
    # qs = scope_store(StockMovement.objects.select_related(
    #     "warehouse", "variant", "variant__product", "variant__product__base_unit", "created_by"), request.user, "warehouse__store")
    
    if store_id:
        qs = qs.filter(warehouse__store_id=store_id)

    if warehouse_id:
        qs = qs.filter(warehouse_id=warehouse_id)
        
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(variant__product__name__icontains=q) | Q(variant__sku__icontains=q)
                       | Q(reference_label__icontains=q) | Q(note__icontains=q))
        
    movement_type = request.GET.get("type")
    if movement_type:
        qs = qs.filter(movement_type=movement_type)
    # if request.GET.get("warehouse"):
    #     qs = qs.filter(warehouse_id=request.GET["warehouse"])
    if request.GET.get("variant"):
        qs = qs.filter(variant_id=request.GET["variant"])
    start, end = parse_date(request.GET.get("from", "")), parse_date(request.GET.get("to", ""))
    if start:
        qs = qs.filter(created_at__gte=day_start(start))
    if end:
        qs = qs.filter(created_at__lt=next_day_start(end))
    return render_list(
        request, 
        qs, 
        title="Stock movements", 
        icon="fa-arrow-right-arrow-left", 
        per_page=40, 
        date_filters=True,
        date_from=request.GET.get("from", ""), 
        date_to=request.GET.get("to", ""),
        search_placeholder="Search product, SKU, reference or note",
        # filters=[choice_filter(request, "type", "All types", StockMovement.Type.choices),
        #          choice_filter(request, "warehouse", "All locations", allowed_warehouses(request.user).values_list("pk", "name"))],
        filters=[
            {
                "name": "store",
                "label": "Select store",
                "selected": store_id or "",
                "options": stores.values_list("pk", "name"),
                "auto_submit": True,
                "clear_field": "warehouse",
            },
            {
                "name": "warehouse",
                "label": "All warehouses",
                "selected": warehouse_id or "",
                "options": warehouses.values_list("pk", "name"),
            },
            choice_filter(
                request,
                "type",
                "All types",
                StockMovement.Type.choices
            ),
        ],
        columns=[Column("When", "created_at", "datetime"), 
                 Column("Location", "warehouse.name"),
                 Column("Product", "variant.display_name"), 
                 Column("Type", "get_movement_type_display", "badge"),
                 Column("Change", "quantity", "qty", "end", suffix="variant.product.base_unit.abbreviation"),
                 Column("Balance", "balance_after", "qty", "end"), 
                 Column("Reference", "reference_label"),
                 Column("By", "created_by.username"), 
                 Column("Note", "note")],
        empty_text="No stock movements yet.",
    )


# ================================================================== adjustments
@access_required(MANAGE)
def adjust(request):
    initial = {}
    if request.GET.get("variant"):
        initial["variant"] = request.GET["variant"]
    form = AdjustForm(request.POST or None, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        reason, qty = form.movement_type_and_sign()
        try:
            services.adjust_stock(warehouse=cd["warehouse"], variant=cd["variant"], quantity=qty, reason=reason,
                                  user=request.user, batch_number=cd["batch_number"], expiry_date=cd["expiry_date"],
                                  note=cd["note"], request=request)
        except StockError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Stock updated for {cd['variant'].display_name}.")
            return redirect("inventory:movement_list")
    return render(request, "form_page.html", {
        "form": form, "title": "Stock adjustment", "submit_label": "Record adjustment",
        "back_url": reverse("inventory:overview"),
        "subtitle": "Use this for corrections, damaged or expired goods. Every change is saved in the stock ledger.",
    })


# ================================================================== transfers
# @access_required(MANAGE)
# def transfer_list(request):
#     qs = StockTransfer.objects.select_related("from_warehouse", "to_warehouse", "created_by").annotate(line_count=Count("items"))
#     qs = scope_store(qs, request.user, "from_warehouse__store")
#     q = request.GET.get("q", "").strip()
#     if q:
#         qs = qs.filter(Q(number__icontains=q) | Q(note__icontains=q))
#     return render_list(
#         request, qs, title="Stock transfers", icon="fa-truck-ramp-box", search_placeholder="Search transfer number",
#         create_url=reverse("inventory:transfer_create"), create_label="New transfer",
#         columns=[Column("Number", "number", "link", link="inventory:transfer_detail"), Column("Date", "created_at", "datetime"),
#                  Column("From", "from_warehouse.name"), Column("To", "to_warehouse.name"),
#                  Column("Lines", "line_count", align="end"), Column("By", "created_by.username"), Column("Status", "status", "status")],
#         actions=[{"label": "View", "url": "inventory:transfer_detail", "icon": "fa-eye"}],
#         empty_text="No transfers yet.",
#     )


@access_required(MANAGE)
def transfer_list(request):

    qs = (
        StockTransfer.objects
        .select_related(
            "from_warehouse",
            "from_warehouse__store",
            "to_warehouse",
            "to_warehouse__store",
            "created_by"
        )
        .annotate(line_count=Count("items"))
    )

    qs = scope_store(
        qs,
        request.user,
        "from_warehouse__store"
    )

    stores = Store.objects.filter(is_active=True)

    user_store_id = scoped_store_id(request.user)

    if user_store_id:
        stores = stores.filter(pk=user_store_id)

    from_store_id = request.GET.get("from_store") or None
    to_store_id = request.GET.get("to_store") or None

    if from_store_id and stores.filter(pk=from_store_id).exists():
        qs = qs.filter(
            from_warehouse__store_id=from_store_id
        )
    else:
        from_store_id = None

    if to_store_id and stores.filter(pk=to_store_id).exists():
        qs = qs.filter(
            to_warehouse__store_id=to_store_id
        )
    else:
        to_store_id = None

    q = request.GET.get("q", "").strip()

    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(note__icontains=q)
        )

    return render_list(
        request,
        qs,
        title="Stock transfers",
        icon="fa-truck-ramp-box",
        search_placeholder="Search transfer number",

        create_url=reverse("inventory:transfer_create"),
        create_label="New transfer",

        filters=[
            {
                "name": "from_store",
                "label": "All source stores",
                "selected": from_store_id or "",
                "options": stores.values_list("pk", "name")
            },
            {
                "name": "to_store",
                "label": "All destination stores",
                "selected": to_store_id or "",
                "options": stores.values_list("pk", "name")
            }
        ],

        columns=[
            Column("Number", "number", "link",
                   link="inventory:transfer_detail"),
            Column("Date", "created_at", "datetime"),
            Column("From Store", "from_warehouse.store.name"),
            Column("From Warehouse", "from_warehouse.name"),
            Column("To Store", "to_warehouse.store.name"),
            Column("To Warehouse", "to_warehouse.name"),
            Column("Lines", "line_count", align="end"),
            Column("By", "created_by.username"),
            Column("Status", "status", "status")
        ],

        actions=[
            {
                "label": "View",
                "url": "inventory:transfer_detail",
                "icon": "fa-eye"
            }
        ],

        empty_text="No transfers yet."
    )


@access_required(MANAGE)
def transfer_create(request):
    form = TransferForm(request.POST or None, user=request.user)
    rows = parse_lines(request.POST, ["variant", "quantity"]) if request.method == "POST" else []
    if request.method == "POST" and form.is_valid():
        try:
            lines = []
            for row in rows:
                variant = get_object_or_404(ProductVariant.objects.select_related("product", "product__base_unit"), pk=row["variant"])
                qty = decimal_or_error(row["quantity"], "Quantity", minimum=Decimal("0.001"), error=StockError)
                if not variant.product.base_unit.allow_decimal and qty != qty.to_integral_value():
                    raise StockError(f"{variant.display_name} cannot be split; use a whole number.")
                lines.append((variant, qty))
            transfer = services.transfer_stock(from_warehouse=form.cleaned_data["from_warehouse"],
                                               to_warehouse=form.cleaned_data["to_warehouse"], lines=lines,
                                               user=request.user, note=form.cleaned_data["note"], request=request)
        except StockError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Transfer {transfer.number} completed.")
            return redirect("inventory:transfer_detail", pk=transfer.pk)
    initial_lines = []
    for row in rows:
        v = ProductVariant.objects.select_related("product", "product__base_unit").filter(pk=row.get("variant") or 0).first()
        if v:
            initial_lines.append({"id": v.pk, "name": v.display_name, "sku": v.sku, "unit": v.product.base_unit.abbreviation,
                                  "values": {"quantity": row.get("quantity", "1")}})
    return render(request, "inventory/transfer_form.html", {"form": form, "initial_lines": initial_lines})


@access_required(MANAGE)
def transfer_detail(request, pk):
    transfer = get_object_or_404(scope_store(StockTransfer.objects.select_related("from_warehouse", "to_warehouse", "created_by"),
                                             request.user, "from_warehouse__store"), pk=pk)
    items = transfer.items.select_related("variant", "variant__product", "variant__product__base_unit", "batch")
    return render(request, "inventory/transfer_detail.html", {"transfer": transfer, "items": items})


# ================================================================== physical counts
# @access_required(MANAGE)
# def count_list(request):
#     qs = scope_store(StockCount.objects.select_related("warehouse", "created_by").annotate(line_count=Count("items")),
#                      request.user, "warehouse__store")
#     return render_list(
#         request, qs, title="Stock counts", icon="fa-clipboard-check", searchable=False,
#         create_url=reverse("inventory:count_create"), create_label="Start a count",
#         columns=[Column("Number", "number", "link", link="inventory:count_detail"), Column("Location", "warehouse.name"),
#                  Column("Started", "created_at", "datetime"), Column("Lines", "line_count", align="end"),
#                  Column("By", "created_by.username"), Column("Status", "status", "status")],
#         actions=[{"label": "Open", "url": "inventory:count_detail", "icon": "fa-eye"}],
#         empty_text="No stock counts yet.",
#     )


@access_required(MANAGE)
def count_list(request):

    # 1. Authorized stores
    stores = Store.objects.filter(is_active=True)

    user_store_id = scoped_store_id(request.user)

    if user_store_id:
        stores = stores.filter(pk=user_store_id)

    # 2. Selected store
    store_id = request.GET.get("store") or None

    if store_id and not stores.filter(pk=store_id).exists():
        store_id = None

    # 3. Authorized warehouses
    warehouses = allowed_warehouses(request.user)

    if store_id:
        warehouses = warehouses.filter(store_id=store_id)
    elif user_store_id:
        warehouses = warehouses.filter(store_id=user_store_id)
    else:
        warehouses = warehouses.none()

    # 4. Selected warehouse
    warehouse_id = request.GET.get("warehouse") or None

    if warehouse_id and not warehouses.filter(pk=warehouse_id).exists():
        warehouse_id = None

    # 5. Stock count records
    qs = StockCount.objects.select_related(
        "warehouse",
        "warehouse__store",
        "created_by"
    ).annotate(
        line_count=Count("items")
    )

    qs = scope_store(qs, request.user, "warehouse__store")

    if store_id:
        qs = qs.filter(warehouse__store_id=store_id)

    if warehouse_id:
        qs = qs.filter(warehouse_id=warehouse_id)

    return render_list(
        request,
        qs,
        title="Stock counts",
        icon="fa-clipboard-check",
        searchable=False,

        create_url=reverse("inventory:count_create"),
        create_label="Start a count",

        filters=[
            {
                "name": "store",
                "label": "Select store",
                "selected": store_id or "",
                "options": stores.values_list("pk", "name"),
                "auto_submit": True,
                "clear_field": "warehouse",
            },
            {
                "name": "warehouse",
                "label": "All warehouses",
                "selected": warehouse_id or "",
                "options": warehouses.values_list("pk", "name"),
            }
        ],

        columns=[
            Column("Number", "number", "link",
                   link="inventory:count_detail"),
            Column("Store", "warehouse.store.name"),
            Column("Warehouse", "warehouse.name"),
            Column("Started", "created_at", "datetime"),
            Column("Lines", "line_count", align="end"),
            Column("By", "created_by.username"),
            Column("Status", "status", "status")
        ],

        actions=[
            {
                "label": "Open",
                "url": "inventory:count_detail",
                "icon": "fa-eye"
            }
        ],

        empty_text="No stock counts yet."
    )


@access_required(MANAGE)
def count_create(request):
    form = CountForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        count = services.create_count(warehouse=form.cleaned_data["warehouse"], user=request.user,
                                      note=form.cleaned_data["note"], category=form.cleaned_data["category"])
        messages.success(request, f"Count {count.number} started with {count.items.count()} lines.")
        return redirect("inventory:count_detail", pk=count.pk)
    return render(request, "form_page.html", {
        "form": form, "title": "Start a physical stock count", "submit_label": "Start count",
        "back_url": reverse("inventory:count_list"),
        "subtitle": "The system lists what it expects to find. You then enter what you actually counted.",
    })


@access_required(MANAGE)
def count_detail(request, pk):
    count = get_object_or_404(scope_store(StockCount.objects.select_related("warehouse", "created_by"),
                                          request.user, "warehouse__store"), pk=pk)
    items = list(count.items.select_related("variant", "variant__product", "variant__product__base_unit", "batch"))
    if request.method == "POST":
        action = request.POST.get("action")
        if count.status != StockCount.Status.OPEN:
            messages.error(request, "This count is closed.")
            return redirect("inventory:count_detail", pk=pk)
        if action in ("save", "apply"):
            try:
                for item in items:
                    raw = request.POST.get(f"counted_{item.pk}", "").strip()
                    item.counted_quantity = decimal_or_error(raw, f"Counted quantity for {item.variant.display_name}",
                                                             minimum=Decimal("0"), error=StockError) if raw != "" else None
                    item.save(update_fields=["counted_quantity"])
                if action == "apply":
                    adjusted = services.apply_count(count, request.user, request=request)
                    messages.success(request, f"Count applied: {adjusted} stock adjustment(s) made.")
                    return redirect("inventory:count_detail", pk=pk)
                messages.success(request, "Counted quantities saved.")
            except StockError as exc:
                messages.error(request, str(exc))
        elif action == "cancel":
            count.status = StockCount.Status.CANCELLED
            count.save(update_fields=["status", "updated_at"])
            messages.success(request, "Count cancelled. No stock was changed.")
        return redirect("inventory:count_detail", pk=pk)
    return render(request, "inventory/count_detail.html", {"count": count, "items": items})


# ================================================================== expiry
# @access_required(VIEW)
# def expiry(request):
#     try:
#         days = int(request.GET.get("days", 30))
#     except ValueError:
#         days = 30
#     days = max(0, min(days, 365))
#     today = dt.date.today()
#     levels = list(expiring_levels(days, scoped_store_id(request.user)))
#     for lvl in levels:
#         left = (lvl.batch.expiry_date - today).days
#         lvl.days_left = left
#         lvl.expiry_state = "Expired" if left < 0 else ("Expires soon" if left <= 7 else "Within window")
#     return render_list(
#         request, levels, title="Expiration tracking", icon="fa-hourglass-half", searchable=False, per_page=40,
#         subtitle=f"Batches that have expired or expire within {days} days.",
#         filters=[{"name": "days", "label": "30 days", "selected": request.GET.get("days", ""),
#                   "options": [("7", "7 days"), ("14", "14 days"), ("60", "60 days"), ("90", "90 days"), ("180", "180 days")]}],
#         columns=[Column("Product", "variant.display_name"), Column("SKU", "variant.sku", "badge"),
#                  Column("Location", "warehouse.name"), Column("Batch", "batch.batch_number"),
#                  Column("Expiry date", "batch.expiry_date", "date"), Column("Days left", "days_left", align="end"),
#                  Column("Quantity", "quantity", "qty", "end", suffix="variant.product.base_unit.abbreviation"),
#                  Column("Status", "expiry_state", "badge")],
#         empty_text="Nothing is expiring in this window.",
#     )


def _expiry_report_data(request):
    """Build the scoped, filtered expiry rows shared by the page and exports."""
    today = dt.date.today()

    stores = Store.objects.filter(is_active=True)
    user_store_id = scoped_store_id(request.user)
    if user_store_id:
        stores = stores.filter(pk=user_store_id)

    store_id = request.GET.get("store") or None
    if store_id and not stores.filter(pk=store_id).exists():
        store_id = None

    warehouses = allowed_warehouses(request.user)
    if store_id:
        warehouses = warehouses.filter(store_id=store_id)

    warehouse_id = request.GET.get("warehouse") or None
    if warehouse_id and not warehouses.filter(pk=warehouse_id).exists():
        warehouse_id = None

    status = request.GET.get("status", "30")
    if status not in {"expired", "7", "30", "60", "90", "all"}:
        status = "30"

    # Load all dated, positive-quantity batches in the authorized location scope.
    # The same base set drives the summary cards, page, and exports.
    levels = expiring_levels(
        days=36500,
        store_id=store_id or user_store_id,
        warehouse_id=warehouse_id,
        include_expired=True,
    )

    rows = []
    for level in levels:
        days_left = (level.batch.expiry_date - today).days
        level.days_left = days_left
        level.days_overdue = abs(days_left) if days_left < 0 else 0
        if days_left < 0:
            level.expiry_state = "Expired"
        elif days_left <= 7:
            level.expiry_state = "Expires soon"
        elif days_left <= 30:
            level.expiry_state = "Upcoming"
        else:
            level.expiry_state = "Within window"
        rows.append(level)

    # Summary values intentionally ignore the status selector, but respect the
    # selected store and warehouse so the cards remain useful while filtering.
    summary = [
        ("Batches with expiry dates", len(rows), "fa-boxes-stacked", "primary"),
        ("Expired", sum(row.days_left < 0 for row in rows), "fa-triangle-exclamation", "danger"),
        ("Expiring in 7 days", sum(0 <= row.days_left <= 7 for row in rows), "fa-clock", "warning"),
        ("Expiring in 30 days", sum(0 <= row.days_left <= 30 for row in rows), "fa-calendar-days", "info"),
    ]

    if status == "expired":
        filtered = [row for row in rows if row.days_left < 0]
    elif status == "all":
        filtered = [row for row in rows if row.days_left >= 0]
    else:
        window = int(status)
        filtered = [row for row in rows if 0 <= row.days_left <= window]

    return {
        "today": today,
        "stores": stores,
        "warehouses": warehouses,
        "store_id": store_id,
        "warehouse_id": warehouse_id,
        "status": status,
        "rows": filtered,
        "summary": summary,
    }


@access_required(VIEW)
def expiry(request):
    data = _expiry_report_data(request)
    page_obj, querystring = paginate(request, data["rows"], per_page=24)
    export_query = request.GET.urlencode()

    return render(request, "inventory/expiry.html", {
        **data,
        "page_obj": page_obj,
        "querystring": querystring,
        "per_page": 24,
        "per_page_options": [12, 24, 48, 96],
        "title": "Expiry tracking",
        "icon": "fa-hourglass-half",
        "subtitle": "Monitor product batches approaching their expiry date across your authorized stores and warehouses.",
        "export_query": export_query,
    })


@access_required(VIEW)
def expiry_export(request):
    data = _expiry_report_data(request)
    rows = data["rows"]
    headers = [
        "Product", "SKU", "Store", "Warehouse", "Batch", "Expiry date",
        "Days remaining", "Quantity", "Unit", "Status",
    ]
    export_rows = [[
        row.variant.display_name,
        row.variant.sku,
        row.warehouse.store.name,
        row.warehouse.name,
        row.batch.batch_number,
        row.batch.expiry_date,
        row.days_left,
        row.quantity,
        row.variant.product.base_unit.abbreviation,
        row.expiry_state,
    ] for row in rows]

    fmt = request.GET.get("format", "csv").lower()
    if fmt in {"csv", "xlsx"}:
        return export_response(fmt, "expiry_tracking", headers, export_rows, sheet_title="Expiry Tracking")

    if fmt == "pdf":
        from io import BytesIO
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

        buffer = BytesIO()
        document = SimpleDocTemplate(
            buffer, pagesize=landscape(A4), rightMargin=10 * mm,
            leftMargin=10 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
        )
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            "ExpiryTitle", parent=styles["Title"], alignment=TA_CENTER,
            textColor=colors.HexColor("#312e81"), spaceAfter=4,
        )
        story = [
            Paragraph("Expiry Tracking Report", title_style),
            Paragraph(f"Generated {data['today'].strftime('%B %d, %Y')} · {len(rows)} batch(es)", styles["Normal"]),
            Spacer(1, 6 * mm),
        ]
        table_data = [["Product / SKU", "Store / Warehouse", "Batch", "Expiry", "Days", "Quantity", "Status"]]
        for row in rows:
            table_data.append([
                f"{row.variant.display_name}\n{row.variant.sku}",
                f"{row.warehouse.store.name}\n{row.warehouse.name}",
                row.batch.batch_number,
                row.batch.expiry_date.strftime("%Y-%m-%d"),
                str(row.days_left),
                f"{row.quantity:,.3f} {row.variant.product.base_unit.abbreviation}",
                row.expiry_state,
            ])
        table = Table(table_data, repeatRows=1, colWidths=[58 * mm, 48 * mm, 30 * mm, 25 * mm, 15 * mm, 35 * mm, 30 * mm])
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2ff")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#312e81")),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("LEADING", (0, 0), (-1, -1), 10),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#dbe1ea")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(table)
        document.build(story)
        response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
        response["Content-Disposition"] = 'attachment; filename="expiry_tracking.pdf"'
        return response

    return HttpResponse("Unsupported export format.", status=400)

