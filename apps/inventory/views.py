import datetime as dt
from uuid import uuid4
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Case, Count, Sum, DecimalField, ExpressionWrapper, F, Q, Value, When, CharField
from django.shortcuts import get_object_or_404, redirect, render
from django.http import HttpResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.tenant_access import tenant_stores, tenant_warehouses
from apps.catalog.business_scope import business_variants
from apps.catalog.models import Brand, Subcategory, Category, ProductBarcode, ProductVariant
from apps.core.authorization_scope import valid_scope_id
from apps.core import store_inventory
from apps.core.crud import render_list
from apps.core.decorators import access_required
from apps.core.inventory_overview_pilot import inventory_overview_access
from apps.core.tables import Column, choice_filter
from apps.core.utils import day_start, decimal_or_error, next_day_start, parse_date, parse_lines, paginate
from apps.core.exporting import export_response

from . import adjustment_review, adjustments, expiry_correction, lot_removal, monitor, replenishment, reporting, services
from .forms import AdjustForm, CountForm, TransferForm
from .models import StockCount, StockCountItem, StockMovement, StockTransfer, StockTransferItem
from .selectors import expiring_levels, inventory_valuation, matching_stock, variant_stock_total
from .services import StockError

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

VIEW, MANAGE = "accounts.view_inventory", "accounts.manage_inventory"


def _selected(request, key, choices):
    value = request.GET.get(key) or None
    if value and (len(value) > 19 or not value.isascii() or not value.isdecimal()
                  or not valid_scope_id(int(value)) or not choices.filter(pk=value).exists()):
        raise PermissionDenied(f"Invalid or unauthorized {key}.")
    return value


def _inventory_filters(request):
    workspace = getattr(request, "inventory_overview_workspace", None)
    stores = tenant_stores(request.user, workspace_business=getattr(workspace, "business_id", None))
    if workspace is not None:
        # Neither querystring identifiers nor primary/POS assignments can
        # widen the selected operational branch.
        if any(len(request.GET.getlist(key)) > 1 for key in ("store", "warehouse", "category", "subcategory", "brand", "variant", "detail")):
            raise PermissionDenied("Ambiguous inventory scope.")
        stores = stores.filter(pk=workspace.branch_id, business_entity_id=workspace.business_id)
        _selected(request, "store", stores)
        store_id = str(workspace.branch_id)
        warehouses = tenant_warehouses(request.user, store=workspace.branch_id, workspace_business=workspace.business_id).filter(
            store__business_entity_id=workspace.business_id,
        )
    else:
        store_id = _selected(request, "store", stores)
        warehouses = tenant_warehouses(request.user, store=store_id)
    return stores, store_id, warehouses, _selected(request, "warehouse", warehouses)


# ================================================================== overview
@inventory_overview_access
def overview(request):
    pilot = getattr(request, "inventory_overview_workspace", None) is not None
    allowed_stores, store_id, allowed, wh_id = _inventory_filters(request)
    scope = allowed.filter(pk=wh_id) if wh_id else allowed

    variants = ProductVariant.objects.filter(
        product__business_entity_id__in=scope.values("store__business_entity_id"),
        product__made_to_order=False, is_active=True, product__is_active=True,
    )
    categories = Category.objects.filter(
        Q(business_entity_id__in=scope.values("store__business_entity_id")) | Q(business_entity__isnull=True))
    if pilot:
        from apps.core import catalog_config
        variants = business_variants(variants, request.inventory_overview_workspace.business_id)
        if catalog_config.enabled():
            categories = categories.filter(business_entity_id=request.inventory_overview_workspace.business_id)
        categories = categories.filter(pk__in=variants.order_by().values("product__category_id"))
        _selected(request, "category", categories)
    if "menu" in request.GET:
        if not pilot or not store_inventory.enabled():
            raise PermissionDenied
        from .menu_availability import dashboard
        return dashboard(request, allowed_stores.get(pk=store_id), allowed, wh_id)
    if "monitor" in request.GET:
        if not pilot or not store_inventory.enabled():
            raise PermissionDenied
        return monitor.dashboard(request, allowed_stores.get(pk=store_id), variants, allowed, scope, wh_id,
                                 _visible_transfers)
    qs = (variants.select_related("product", "product__category", "product__base_unit")
          .annotate(qty=variant_stock_total(warehouses=scope))
          .annotate(state=Case(When(qty__lte=0, then=Value("Out of stock")),
                               When(qty__lte=F("product__reorder_level"), then=Value("Low stock")),
                               default=Value("In stock"), output_field=CharField())))
    if not scope.exists():
        qs = qs.none()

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
    workspace = getattr(request, "inventory_overview_workspace", None)
    full = pilot and store_inventory.enabled()
    extra_filters = []
    if full:
        brands = Brand.objects.filter(business_entity_id=workspace.business_id,
                                      pk__in=variants.order_by().values("product__brand_id"))
        subs = Subcategory.objects.filter(category__in=categories, pk__in=variants.filter(
            product__subcategory__category_id=F("product__category_id"),
        ).order_by().values("product__subcategory_id")).select_related("category")
        if request.GET.get("category"):
            subs = subs.filter(category_id=request.GET["category"])
        if _selected(request, "brand", brands):
            qs = qs.filter(product__brand_id=request.GET["brand"])
        if _selected(request, "subcategory", subs):
            qs = qs.filter(product__subcategory_id=request.GET["subcategory"],
                           product__subcategory__category_id=F("product__category_id"))
        extra_filters = [
            choice_filter(request, "subcategory", "All subcategories",
                          [(s.pk, f"{s.category.name} / {s.name}") for s in subs]),
            choice_filter(request, "brand", "All brands", brands.values_list("pk", "name")),
        ]
    columns = [
        Column("SKU", "sku", "badge"), 
        Column("Product", "display_name"), Column("Category", "product.category.name"),
        Column("In stock", "qty", "qty", "end", suffix="product.base_unit.abbreviation"),
        Column("Reorder at", "product.reorder_level", "qty", "end"), 
        Column("Level", "state", "status_label")
    ]
    summary = []
    cost = (store_inventory.report_allowed(request, "stock", "view_cost") if pilot
            else request.user.has_perm("accounts.view_cost_price"))
    if pilot and not cost:
        qs = qs.defer("cost_price")
    if cost:
        qs = qs.annotate(value=ExpressionWrapper(
            F("qty") * F("cost_price"), output_field=DecimalField(max_digits=26, decimal_places=7),
        ))
        columns.insert(5, Column("Value (cost)", "value", "money", "end"))
        store = allowed_stores.filter(pk=store_id).first() if store_id else None
        symbol = store.currency_symbol if store else "₱"
        total = (qs.aggregate(total=Sum("value"))["total"] or 0) if pilot else inventory_valuation(warehouses=scope)
        summary.append(("Stock value at cost", f"{symbol}{total:,.2f}"))
    
    from .models import StockLevel
    show_packs = StockLevel.objects.filter(matching_stock(), warehouse__in=scope, packed__gt=0,
                                            variant__in=variants).exists()
    if show_packs:
        qs = qs.annotate(sealed=variant_stock_total(warehouses=scope, packed=True)).annotate(
            unpacked=F("qty") - F("sealed"))
        columns[4:4] = [Column("Unpacked", "unpacked", "qty", "end"),
                        Column("In packages", "sealed", "qty", "end")]
    qs = qs.order_by("product__name", "name", "pk")
    toolbar = reporting.downloads(request, "stock")
    if request.GET.get("format"):
        return reporting.stock_file(request.GET["format"], qs, cost, show_packs)
    adjust = store_inventory.visible(request.user, workspace, "inventory:adjust") if full else False
    if full:
        toolbar.insert(0, {"url": "inventory:overview", "label": "Inventory monitor",
                           "icon": "fa-chart-line", "query": "?monitor=stock" + (f"&warehouse={wh_id}" if wh_id else "")})
        toolbar.insert(1, {"url": "inventory:overview", "label": "Menu availability",
                           "icon": "fa-mug-hot", "query": "?menu=1" + (f"&warehouse={wh_id}" if wh_id else "")})
        toolbar.insert(2, {"url": "inventory:overview", "label": "Featured recipes",
                           "icon": "fa-star", "query": "?menu=1&featured=1" + (f"&warehouse={wh_id}" if wh_id else "")})
        review = store_inventory.visible(request.user, workspace, "inventory:movement_list")
        if _selected(request, "detail", qs):
            return reporting.balances(request, get_object_or_404(qs, pk=request.GET["detail"]),
                                      scope, review, adjust)
        for permitted, route, label, icon in (
            (review, "inventory:movement_list", "Movements", "fa-arrow-right-arrow-left"),
            (store_inventory.visible(request.user, workspace, "inventory:expiry"),
             "inventory:expiry", "Expiry", "fa-hourglass-half"),
        ):
            if permitted:
                toolbar.append({"url": route, "label": label, "icon": icon,
                                "query": f"?warehouse={wh_id}" if wh_id else ""})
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
                categories.values_list("pk", "name")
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

    if full:
        filters[2].update(auto_submit=True, clear_field="subcategory")
        filters[3:3] = extra_filters
    return render_list(
        request,
        qs,
        stock_details=full,
        title="Stock overview (pilot)" if pilot else "Stock overview",
        icon="fa-boxes-stacked", 
        per_page=30,
        search_placeholder="Search name, SKU or barcode", 
        summary=summary,
        toolbar=toolbar if pilot else [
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
        create_url=reverse("inventory:adjust") if adjust or (not pilot and request.user.has_perm(MANAGE)) else None, create_label="Adjust stock",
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
@store_inventory.inventory_access("inventory:movement_list", VIEW)
def movement_list(request):
    stores, store_id, warehouses, warehouse_id = _inventory_filters(request)

    qs = StockMovement.objects.select_related(
        "warehouse",
        "warehouse__store",
        "variant",
        "variant__product",
        "variant__product__base_unit",
        "created_by",
    )
    qs = qs.filter(matching_stock(), warehouse__store__in=stores)
    if getattr(request, "inventory_overview_workspace", None):
        qs = qs.filter(warehouse__in=warehouses)
    qs = qs.select_related("batch").defer("unit_cost", "variant__cost_price")
    # qs = scope_store(StockMovement.objects.select_related(
    #     "warehouse", "variant", "variant__product", "variant__product__base_unit", "created_by"), request.user, "warehouse__store")
    
    if store_id:
        qs = qs.filter(warehouse__store_id=store_id)

    if warehouse_id:
        qs = qs.filter(warehouse_id=warehouse_id)
        
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(variant__product__name__icontains=q) | Q(variant__sku__icontains=q)
                       | Q(batch__batch_number__icontains=q) | Q(reference_label__icontains=q) | Q(note__icontains=q))
        
    movement_type = request.GET.get("type")
    if movement_type:
        qs = qs.filter(movement_type=movement_type)
    # if request.GET.get("warehouse"):
    #     qs = qs.filter(warehouse_id=request.GET["warehouse"])
    if request.GET.get("variant"):
        value = request.GET["variant"]
        if not (value.isascii() and value.isdecimal() and len(value) <= 19 and valid_scope_id(int(value))):
            raise PermissionDenied
        qs = qs.filter(variant_id=value)
    qs = _created_dates(request, qs)
    toolbar = reporting.downloads(request, "movements")
    if request.GET.get("format"):
        return reporting.movement_file(request.GET["format"], qs)
    return render_list(
        request,
        qs,
        toolbar=toolbar,
        movement_variant=request.GET.get("variant"),
        title="Stock movements",
        icon="fa-arrow-right-arrow-left", 
        per_page=40, 
        date_filters=True,
        date_from=request.GET.get("from", ""), 
        date_to=request.GET.get("to", ""),
        search_placeholder="Search product, SKU, batch, reference or note",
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
                 Column("Batch", "batch.batch_number"),
                 Column("Type", "get_movement_type_display", "badge"),
                 Column("Change", "quantity", "qty", "end", suffix="variant.product.base_unit.abbreviation"),
                 Column("Balance", "balance_after", "qty", "end"), 
                 Column("Reference", "reference_label"),
                 Column("By", "created_by.username"), 
                 Column("Note", "note")],
        empty_text="No stock movements yet.",
    )


# ================================================================== adjustments
@store_inventory.inventory_access("inventory:adjust", MANAGE)
def adjust(request):
    workspace = getattr(request, "inventory_overview_workspace", None)
    mode = request.GET.get("mode")
    if not workspace and (mode in ("request", "history") or "lot" in request.GET):
        raise PermissionDenied
    if workspace and not mode and request.adjustment_access != "direct":
        return redirect(adjustment_review.history_url())
    if mode == "expiry":
        return expiry_correction.page(request, workspace)
    initial = {"store": workspace.branch_id} if workspace else {}
    if not workspace and request.GET.get("variant"):
        initial["variant"] = request.GET["variant"]
    form = AdjustForm(request.POST or None, user=request.user, workspace=workspace, initial=initial)
    if workspace:
        from django import forms
        form.fields["store"].queryset = form.fields["store"].queryset.filter(
            pk=workspace.branch_id, business_entity_id=workspace.business_id,
        )
        form.fields["warehouse"].queryset = form.fields["warehouse"].queryset.filter(
            store_id=workspace.branch_id, is_active=True,
        )
        field = form.fields["variant"]
        field.widget = forms.Select(attrs={"class": "form-select"})
        field.queryset = business_variants(field.queryset, workspace.business_id).filter(
            product__made_to_order=False, product__is_active=True, is_active=True,
        ).order_by("product__name", "sku")
        if request.method == "GET":
            for key in ("variant", "warehouse"):
                selected = _selected(request, key, form.fields[key].queryset)
                if selected:
                    form.initial[key] = selected

        if mode == "request" and "waste" in request.GET:
            from . import wastage
            return wastage.request_page(request, workspace, form)
        if "lot" in request.GET and mode in (None, "request"):
            return lot_removal.page(request, workspace, form)
        if mode == "history":
            return adjustment_review.history(request, workspace, form)
        if mode == "request" or request.method == "GET" or "rows-TOTAL_FORMS" in request.POST:
            return adjustments.worksheet(request, workspace, form)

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
            if workspace and not store_inventory.visible(request.user, workspace, "inventory:movement_list"):
                return redirect("stores:store_management")
            return redirect("inventory:movement_list")
    return render(request, "form_page.html", {
        "form": form, "title": "Stock adjustment", "submit_label": "Record adjustment",
        "inventory_revision": workspace.revision if workspace else None,
        "back_url": reverse("stores:store_management" if workspace else "inventory:overview"),
        "subtitle": "Use this for corrections, damaged or expired goods. Every change is saved in the stock ledger.",
    })


# ================================================================== transfers
def _stock_quantity(raw, minimum):
    from django import forms
    try:
        return forms.DecimalField(max_digits=14, decimal_places=3, min_value=minimum).clean(raw)
    except forms.ValidationError as exc:
        raise StockError("Enter a valid quantity with up to three decimal places.") from exc


def _visible_transfers(user, workspace):
    warehouses = tenant_warehouses(user, workspace_business=getattr(workspace, "business_id", None))
    invalid = StockTransferItem.objects.exclude(matching_stock("transfer__from_warehouse"))
    return StockTransfer.objects.exclude(pk__in=invalid.values("transfer_id")).filter(
        from_warehouse__in=warehouses,
        to_warehouse__in=warehouses,
        from_warehouse__store__business_entity_id=F("to_warehouse__store__business_entity_id"),
    ).select_related("from_warehouse__store", "to_warehouse__store", "created_by")


def _created_dates(request, qs):
    for key in ("from", "to"):
        raw = request.GET.get(key)
        if raw:
            day = parse_date(raw)
            if not day or day == dt.date.max or len(request.GET.getlist(key)) != 1:
                return qs.none()
            qs = (qs.filter(created_at__gte=day_start(day)) if key == "from"
                  else qs.filter(created_at__lt=next_day_start(day)))
    return qs


@store_inventory.inventory_access("inventory:transfer_list", MANAGE)
def transfer_list(request):
    workspace = getattr(request, "inventory_overview_workspace", None)
    stores = tenant_stores(request.user, workspace_business=getattr(workspace, "business_id", None))
    if workspace:
        stores = stores.filter(business_entity_id=workspace.business_id)
    from_store_id = _selected(request, "from_store", stores)
    to_store_id = _selected(request, "to_store", stores)
    qs = _visible_transfers(request.user, workspace).annotate(line_count=Count("items"))
    if workspace:
        qs = qs.filter(Q(from_warehouse__store_id=workspace.branch_id)
                       | Q(to_warehouse__store_id=workspace.branch_id))
    if from_store_id:
        qs = qs.filter(from_warehouse__store_id=from_store_id)
    if to_store_id:
        qs = qs.filter(to_warehouse__store_id=to_store_id)

    q = request.GET.get("q", "").strip()

    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(note__icontains=q)
        )

    can_open = not workspace or store_inventory.visible(request.user, workspace, "inventory:transfer_detail")
    toolbar = []
    if workspace and can_open and store_inventory.visible(
            request.user, workspace, "inventory:transfer_create", transfer_action="request"):
        toolbar.append({"url": "inventory:transfer_create", "query": "?mode=request",
                        "label": "Request stock", "icon": "fa-truck-ramp-box"})
    if request.GET.get("status"):
        qs = qs.filter(status=request.GET["status"])
    if request.GET.get("queue") == "active":
        qs = qs.filter(status__in=replenishment.ACTIVE)
    qs = _created_dates(request, qs)
    totals = qs.aggregate(**{state: Count("pk", filter=Q(status=state), distinct=True)
                             for state in replenishment.ACTIVE})
    can_create = can_open and (not workspace or store_inventory.visible(request.user, workspace, "inventory:transfer_create"))
    return render_list(
        request,
        qs, toolbar=toolbar,
        summary=[(replenishment.STATES[k], v) for k, v in totals.items()] if workspace else [],
        title="Stock transfers",
        date_filters=True, date_from=request.GET.get("from", ""), date_to=request.GET.get("to", ""),
        icon="fa-truck-ramp-box",
        search_placeholder="Search transfer number or note",

        create_url=None if not can_create else reverse("inventory:transfer_create"),
        create_label="Immediate transfer" if workspace else "New transfer",

        filters=[
            choice_filter(request, "status", "All statuses", list(replenishment.STATES.items())),
            choice_filter(request, "queue", "All transfers", [("active", "Still open")]),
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
            Column("Number", "number") if not can_open else Column("Number", "number",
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

        actions=[] if not can_open else [
            {
                "label": "View",
                "url": "inventory:transfer_detail",
                "icon": "fa-eye"
            }
        ],

        empty_text="No transfers yet."
    )


@store_inventory.inventory_access("inventory:transfer_create", MANAGE)
def transfer_create(request):
    workspace = getattr(request, "inventory_overview_workspace", None)
    requested = store_inventory.requesting(request)
    if not workspace and ("mode" in request.GET or "request_key" in request.POST):
        raise PermissionDenied
    if not requested and "request_key" in request.POST:
        raise PermissionDenied
    form = TransferForm(request.POST or None, user=request.user, workspace=workspace)
    choices = None
    if workspace:
        fixed = "to" if requested else "from"
        form.initial[fixed + "_store"] = workspace.branch_id
        for prefix in ("from", "to"):
            stores = form.fields[prefix + "_store"]
            locations = form.fields[prefix + "_warehouse"]
            stores.queryset = stores.queryset.filter(business_entity_id=workspace.business_id, is_active=True)
            if prefix == fixed:
                stores.queryset = stores.queryset.filter(pk=workspace.branch_id)
            elif requested:
                stores.queryset = stores.queryset.exclude(pk=workspace.branch_id)
            locations.queryset = locations.queryset.filter(store__in=stores.queryset, is_active=True)
        choices = business_variants(ProductVariant.objects.all(), workspace.business_id).select_related(
            "product", "product__base_unit",
        ).filter(
            product__made_to_order=False, product__is_active=True, is_active=True,
        ).order_by("product__name", "sku")
    if workspace and request.method == "GET" and "lookup" in request.GET:
        return adjustments.lookup(request, choices.select_related("product__category"), workspace)
    rows = parse_lines(request.POST, ["variant", "quantity"]) if request.method == "POST" else []
    valid = request.method == "POST" and form.is_valid()
    source = form.cleaned_data.get("from_warehouse") if form.is_bound else None
    variants = ProductVariant.objects.none()
    if workspace:
        variants = choices
        if len(request.POST.getlist("variant")) != len(request.POST.getlist("quantity")):
            raise PermissionDenied
        for row in rows:
            value = row["variant"]
            if not value:
                form.add_error(None, "Choose a product for each line or remove the empty line.")
                valid = False
            elif not (value.isascii() and value.isdecimal() and len(value) <= 19 and valid_scope_id(int(value))):
                raise PermissionDenied
    elif source:
        variants = ProductVariant.objects.select_related("product", "product__base_unit").filter(
            product__made_to_order=False, product__business_entity_id=source.store.business_entity_id,
        )
    if valid:
        try:
            lines = []
            for row in rows:
                variant = get_object_or_404(variants, pk=row["variant"])
                qty = (_stock_quantity(row["quantity"], Decimal("0.001")) if workspace else
                       decimal_or_error(row["quantity"], "Quantity", minimum=Decimal("0.001"), error=StockError))
                if not variant.product.base_unit.allow_decimal and qty != qty.to_integral_value():
                    raise StockError(f"{variant.display_name} cannot be split; use a whole number.")
                lines.append((variant, qty))
            if requested:
                transfer = replenishment.submit(request, form.cleaned_data["from_warehouse"],
                                                form.cleaned_data["to_warehouse"], lines, form.cleaned_data["note"])
            else:
                transfer = services.transfer_stock(from_warehouse=form.cleaned_data["from_warehouse"],
                                                   to_warehouse=form.cleaned_data["to_warehouse"], lines=lines,
                                                   user=request.user, note=form.cleaned_data["note"], request=request)
        except StockError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Stock request {transfer.number} submitted." if requested
                             else f"Transfer {transfer.number} completed.")
            return redirect("inventory:transfer_detail", pk=transfer.pk)
    initial_lines = []
    for row in rows:
        v = variants.filter(pk=row.get("variant") or 0).first()
        if v:
            initial_lines.append({"id": v.pk, "name": v.display_name, "sku": v.sku, "unit": v.product.base_unit.abbreviation,
                                  "values": {"quantity": row.get("quantity", "1")}})
    return render(request, "inventory/transfer_form.html", {
        "form": form, "initial_lines": initial_lines,
        "requested": requested, "request_key": request.POST.get("request_key") or uuid4(),
        "inventory_revision": workspace.revision if workspace else None,
    })


@store_inventory.inventory_access("inventory:transfer_detail", MANAGE)
def transfer_detail(request, pk):
    workspace = getattr(request, "inventory_overview_workspace", None)
    transfers = _visible_transfers(request.user, workspace)
    if workspace:
        transfers = transfers.filter(
            Q(from_warehouse__store_id=workspace.branch_id) | Q(to_warehouse__store_id=workspace.branch_id),
            from_warehouse__store__business_entity_id=workspace.business_id,
        )
    post = request.method == "POST"
    if post and not workspace:
        raise PermissionDenied
    transfer = get_object_or_404(transfers.select_for_update() if post else transfers, pk=pk)
    if post:
        try:
            replenishment.transition(request, transfer)
        except StockError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{transfer.number} · {replenishment.STATES[transfer.status]}")
        return redirect("inventory:transfer_detail", pk=pk)
    items = transfer.items.select_related("variant", "variant__product", "variant__product__base_unit", "batch")
    actions = []
    if workspace and transfer.request_key:
        actions = [a for a in replenishment.actions(transfer, workspace, request.user)
                   if store_inventory.visible(request.user, workspace, "inventory:transfer_detail", transfer_action=a)]
    events = list(transfer.events.select_related("actor").order_by("-pk")) if transfer.request_key else []
    return render(request, "inventory/transfer_detail.html", {
        "transfer": transfer, "items": items, "events": events, "steps": actions,
        "revision": workspace.revision if workspace else None,
        "state": replenishment.STATES.get(transfer.status, transfer.status),
    })


# ================================================================== physical counts
def _visible_counts(warehouses):
    invalid = StockCountItem.objects.exclude(matching_stock("count__warehouse"))
    return StockCount.objects.filter(warehouse__in=warehouses).exclude(pk__in=invalid.values("count_id"))


@store_inventory.inventory_access("inventory:count_list", MANAGE)
def count_list(request):
    workspace = getattr(request, "inventory_overview_workspace", None)
    stores, store_id, warehouses, warehouse_id = _inventory_filters(request)
    qs = _visible_counts(warehouses).select_related(
        "warehouse",
        "warehouse__store",
        "created_by"
    ).annotate(
        line_count=Count("items")
    )

    if warehouse_id:
        qs = qs.filter(warehouse_id=warehouse_id)

    qs = _created_dates(request, qs)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(note__icontains=q))
    if request.GET.get("status"):
        qs = qs.filter(status=request.GET["status"])
    can_open = not workspace or store_inventory.visible(request.user, workspace, "inventory:count_detail")
    can_create = can_open and (not workspace or store_inventory.visible(request.user, workspace, "inventory:count_create"))
    return render_list(
        request,
        qs,
        title="Stock counts",
        icon="fa-clipboard-check",
        search_placeholder="Search count number or note",
        date_filters=True, date_from=request.GET.get("from", ""), date_to=request.GET.get("to", ""),

        create_url=None if not can_create else reverse("inventory:count_create"),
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
            },
            choice_filter(request, "status", "All statuses", StockCount.Status.choices),
        ],

        columns=[
            Column("Number", "number") if not can_open else Column("Number", "number",
                   link="inventory:count_detail"),
            Column("Store", "warehouse.store.name"),
            Column("Warehouse", "warehouse.name"),
            Column("Started", "created_at", "datetime"),
            Column("Lines", "line_count", align="end"),
            Column("By", "created_by.username"),
            Column("Status", "get_status_display", "status")
        ],

        actions=[] if not can_open else [
            {
                "label": "Open",
                "url": "inventory:count_detail",
                "icon": "fa-eye"
            }
        ],

        empty_text="No stock counts yet."
    )


@store_inventory.inventory_access("inventory:count_create", MANAGE)
def count_create(request):
    workspace = getattr(request, "inventory_overview_workspace", None)
    form = CountForm(request.POST or None, user=request.user, workspace=workspace)
    if workspace:
        form.initial["store"] = workspace.branch_id
        form.fields["store"].queryset = form.fields["store"].queryset.filter(pk=workspace.branch_id)
        form.fields["warehouse"].queryset = form.fields["warehouse"].queryset.filter(
            store_id=workspace.branch_id, is_active=True,
        )
        from apps.core import catalog_config
        categories = Category.objects.filter(business_entity_id=workspace.business_id)
        if not catalog_config.enabled():
            categories = categories | Category.objects.filter(business_entity__isnull=True)
        form.fields["category"].queryset = categories.filter(pk__in=ProductVariant.objects.filter(
            product__made_to_order=False, product__business_entity_id=workspace.business_id,
        ).values("product__category_id"))
    if request.method == "POST" and form.is_valid():
        count = services.create_count(request=request, warehouse=form.cleaned_data["warehouse"], user=request.user,
                                      note=form.cleaned_data["note"], category=form.cleaned_data["category"],
                                      blind=form.cleaned_data.get("counting_mode") != "visible")
        messages.success(request, f"Count {count.number} started with {count.items.count()} lines.")
        return redirect("inventory:count_detail", pk=count.pk)
    return render(request, "form_page.html", {
        "inventory_revision": workspace.revision if workspace else None,
        "form": form, "title": "Start a physical stock count", "submit_label": "Start count",
        "back_url": reverse("inventory:count_list"),
        "subtitle": ("Count all listed lots, then submit for independent approval. Choose a category for a smaller sheet."
                     if workspace else "Enter the quantities you physically counted."),
    })


@store_inventory.inventory_access("inventory:count_detail", MANAGE)
@transaction.atomic
def count_detail(request, pk):
    workspace = getattr(request, "inventory_overview_workspace", None)
    warehouses = tenant_warehouses(request.user, workspace_business=getattr(workspace, "business_id", None))
    if workspace:
        warehouses = warehouses.filter(store_id=workspace.branch_id)
    counts = _visible_counts(warehouses)
    if request.method == "POST":
        counts = counts.select_for_update()
    count = get_object_or_404(counts.select_related("warehouse", "created_by"), pk=pk)
    if workspace:
        from . import physical_counts
        return physical_counts.detail(request, workspace, count)
    if count.requires_review:
        raise PermissionDenied
    items = list(count.items.select_related("variant", "variant__product", "variant__product__base_unit", "batch"))
    if request.method == "POST":
        action = request.POST.get("action")
        if count.status != StockCount.Status.OPEN:
            messages.error(request, "This count is closed.")
            return redirect("inventory:count_detail", pk=pk)
        if action in ("save", "apply"):
            try:
                from .physical_counts import entry_fields
                fields = entry_fields(request.POST, items)
                for item in items:
                    raw = fields[f"counted_{item.pk}"].strip()
                    item.counted_quantity = decimal_or_error(
                        raw, f"Counted quantity for {item.variant.display_name}",
                        minimum=Decimal("0"), error=StockError,
                    ) if raw != "" else None
                    item.save(update_fields=["counted_quantity"])
                if action == "apply":
                    adjusted = services.apply_count(count, request.user, request=request)
                    messages.success(request, f"Count applied: {adjusted} stock adjustment(s) made.")
                    return redirect("inventory:count_detail", pk=pk)
                messages.success(request, "Counted quantities saved.")
            except StockError as exc:
                transaction.set_rollback(True)
                messages.error(request, str(exc))
        elif action == "cancel":
            count.status = StockCount.Status.CANCELLED
            count.save(update_fields=["status", "updated_at"])
            messages.success(request, "Count cancelled. No stock was changed.")
        return redirect("inventory:count_detail", pk=pk)
    return render(request, "inventory/count_detail.html", {
        "count": count, "items": items, "can_save": True, "can_apply": True, "can_cancel": True,
    })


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
    today = timezone.localdate()

    stores, store_id, warehouses, warehouse_id = _inventory_filters(request)
    status = request.GET.get("status", "30")
    if status not in {"quarantine", "expired", "7", "30", "60", "90", "all"}:
        status = "30"

    # Load all dated, positive-quantity batches in the authorized location scope.
    # The same base set drives the summary cards, page, and exports.
    levels = expiring_levels(
        days=36500, today=today,
        store_id=store_id,
        warehouse_id=warehouse_id,
        include_expired=True,
    ).filter(warehouse__in=warehouses)

    categories = Category.objects.filter(business_entity_id__in=stores.values("business_entity_id"))
    category_id = _selected(request, "category", categories)
    if category_id:
        levels = levels.filter(variant__product__category_id=category_id)
    q = request.GET.get("q", "").strip()
    if q:
        levels = levels.filter(Q(variant__product__name__icontains=q)
                               | Q(variant__sku__icontains=q) | Q(batch__batch_number__icontains=q))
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

    if status == "quarantine":
        filtered = [row for row in rows if row.quarantined > 0]
    elif status == "expired":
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
        "categories": categories, "category_id": category_id, "q": q,
        "summary": summary,
    }


@store_inventory.inventory_access("inventory:expiry", VIEW)
def expiry(request):
    workspace = getattr(request, "inventory_overview_workspace", None)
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
        "lot_rights": lot_removal.access(request.user, workspace),
        "can_correct_expiry": workspace and expiry_correction.available(request, workspace),
        "can_export_expiry": not workspace or store_inventory.visible(request.user, workspace, store_inventory.EXPORT),
        "export_query": export_query,
    })


@store_inventory.inventory_access("inventory:expiry_export", VIEW)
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
