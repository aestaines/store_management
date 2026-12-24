
import datetime as dt
from decimal import Decimal, InvalidOperation
from pathlib import Path
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, F, OuterRef, Prefetch, Q, Subquery
from django.http import HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_GET

from django.core.paginator import Paginator
from .product_deletion import (
    get_product_deletion_checks,
    permanently_delete_product,
)

from apps.audit_logs import services as audit
from apps.core.crud import (apply_search, delete_with_audit, model_form_view, render_list, save_form_with_audit)
from apps.core.decorators import access_any, access_required
from apps.core.exporting import export_response
from apps.stores.models import BusinessEntity
from apps.stores.selectors import get_active_store
from apps.stores import workspace
from apps.core.tables import Column, choice_filter

from . import ean, importer
from .forms import (BRAND_FIELDS, BarcodeForm, BrandForm, CATEGORY_FIELDS, CategoryForm, ConversionForm,
                    ImportForm, PRODUCT_FIELDS, ProductForm, SUBCATEGORY_FIELDS, SubcategoryForm, UNIT_FIELDS,
                    UnitForm, VariantForm)
from .models import (Brand, Category, Product, ProductBarcode, ProductVariant, Subcategory, UnitConversion,
                     UnitOfMeasurement)
from .services import ConversionError, conversion_factor, missing_conversions, search_variants

from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate,
    Table,
    TableStyle,
    Paragraph,
    Spacer,
    Image as RLImage,
)

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont



# pdfmetrics.registerFont(
#     TTFont("DejaVuSans", "path/to/DejaVuSans.ttf")
# )

Action = audit.Action
VIEW, MANAGE = "accounts.view_products", "accounts.manage_products"


def _business_id(request):
    store = get_active_store(request.user)
    selected = getattr(request, "session", {}).get(workspace.KEY)
    if store is None or selected:
        branch = workspace.current(request)
        if branch is not None and workspace.primary_owner_branches(request.user).filter(pk=branch.pk).exists():
            from apps.core.entitlements import module_status

            if not module_status(business_id=branch.business_entity_id, key="aes.retail.catalog",
                                 branch_id=branch.pk).entitled:
                raise PermissionDenied
            return branch.business_entity_id
        if selected and (branch is None or store is None or branch.business_entity_id != store.business_entity_id):
            # Do not silently write to the duty tenant when a selected
            # workspace has expired or points to a different business.
            raise PermissionDenied
    # Other module entry points and POS continue to use the existing
    # operational assignment; a workspace branch is not a duty assignment.
    if store is None:
        # Legacy installations can prepare an unassigned catalog before store setup.
        if BusinessEntity.objects.exists():
            raise PermissionDenied
        return None
    if store.business_entity_id is not None and request.user.store_id != store.pk:
        # The legacy selector can fall back to an unrelated default store.
        from apps.accounts.tenant_access import tenant_stores
        if not tenant_stores(request.user).filter(pk=store.pk).exists():
            raise PermissionDenied
    return store.business_entity_id


def _products(request):
    return Product.objects.filter(business_entity_id=_business_id(request))


def _variants(request):
    return ProductVariant.objects.filter(product__business_entity_id=_business_id(request))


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
                                   product_count=Count("products", filter=Q(products__business_entity_id=_business_id(request)), distinct=True))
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
    from apps.core.lifecycle import blocked
    if blocked(request, obj):
        return redirect(f"catalog:{redirect_name}")
    obj.is_active = not obj.is_active
    obj.save(update_fields=["is_active", "updated_at"])
    audit.record(Action.UPDATE, "catalog", request=request, instance=obj, old=old, new={"is_active": obj.is_active},
                 message=f"'{obj}' {'activated' if obj.is_active else 'deactivated'}")
    messages.success(request, f"'{obj}' is now {'active' if obj.is_active else 'inactive'}.")
    return redirect(f"catalog:{redirect_name}")


# ================================================================== subcategories
@access_required(VIEW)
def subcategory_list(request):
    qs = Subcategory.objects.select_related("category").annotate(product_count=Count("products", filter=Q(products__business_entity_id=_business_id(request)), distinct=True))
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
    qs = Brand.objects.annotate(product_count=Count("products", filter=Q(products__business_entity_id=_business_id(request)), distinct=True))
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
    return _save_conversion(request, get_object_or_404(_products(request), pk=pk))


@access_required(MANAGE)
@require_POST
def conversion_delete(request, pk):
    conversions = UnitConversion.objects.filter(Q(product__isnull=True) | Q(product__in=_products(request)))
    conv = get_object_or_404(conversions, pk=pk)
    back = reverse("catalog:product_detail", args=[conv.product_id]) if conv.product_id else reverse("catalog:unit_list")
    text = str(conv)
    audit.record(Action.DELETE, "catalog", request=request, instance=conv, old={"conversion": text},
                 message="Unit conversion deleted")
    conv.delete()
    messages.success(request, f"Deleted: {text}")
    return redirect(back)


# ================================================================== products
def _product_queryset(request):
    from apps.inventory.selectors import product_stock_total

    default_variants = ProductVariant.objects.filter(
        is_default=True,
    ).prefetch_related("barcodes")

    business_id = _business_id(request)
    return (Product.objects.filter(business_entity_id=business_id).select_related(
                "category", "subcategory", "brand", "base_unit",
                "purchase_unit", "selling_unit",
            )
            .prefetch_related(Prefetch(
                "variants",
                queryset=default_variants,
                to_attr="prefetched_default",
            ))
            .annotate(stock_total=product_stock_total(business_entity_id=business_id)))


def _filtered_product_queryset(request):
    qs = _product_queryset(request)

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(name__icontains=q)
            | Q(brand__name__icontains=q)
            | Q(
                pk__in=ProductVariant.objects.filter(
                    Q(sku__icontains=q)
                    | Q(barcodes__code__icontains=q)
                ).values("product_id")
            )
        )

    category_ids = [
        value
        for value in request.GET.getlist("category")
        if value.isdigit()
    ]

    if category_ids:
        qs = qs.filter(category_id__in=category_ids)

    subcategory_ids = [
        value
        for value in request.GET.getlist("subcategory")
        if value.isdigit()
    ]

    if subcategory_ids:
        valid_subcategory_ids = Subcategory.objects.filter(
            pk__in=subcategory_ids,
        )

        if category_ids:
            valid_subcategory_ids = valid_subcategory_ids.filter(
                category_id__in=category_ids,
            )

        qs = qs.filter(
            subcategory_id__in=valid_subcategory_ids.values("pk")
        )
    
    brand_ids = [
        value
        for value in request.GET.getlist("brand")
        if value.isdigit()
    ]

    if brand_ids:
        qs = qs.filter(brand_id__in=brand_ids)

    status = request.GET.get("status", "active")
    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "archived":
        qs = qs.filter(is_active=False)

    expiry_tracking = request.GET.get("expiry_tracking")
    if expiry_tracking == "tracked":
        qs = qs.filter(track_expiry=True)
    elif expiry_tracking == "not_tracked":
        qs = qs.filter(track_expiry=False)

    batch_tracking = request.GET.get("batch_tracking")
    if batch_tracking == "tracked":
        qs = qs.filter(track_batches=True)
    elif batch_tracking == "not_tracked":
        qs = qs.filter(track_batches=False)

    tax_type = request.GET.get("tax_type")
    if tax_type in Product.TaxType.values:
        qs = qs.filter(tax_type=tax_type)

    sc_pwd_eligible = request.GET.get("sc_pwd_eligible")
    if sc_pwd_eligible == "yes":
        qs = qs.filter(is_sc_pwd_20_eligible=True)
    elif sc_pwd_eligible == "no":
        qs = qs.filter(is_sc_pwd_20_eligible=False)

    bnpc_eligible = request.GET.get("bnpc_eligible")
    if bnpc_eligible == "yes":
        qs = qs.filter(is_bnpc_5_eligible=True)
    elif bnpc_eligible == "no":
        qs = qs.filter(is_bnpc_5_eligible=False)

    stock = request.GET.get("stock")
    if stock == "in":
        qs = qs.filter(stock_total__gt=0)
    elif stock == "low":
        qs = qs.filter(
            stock_total__gt=0,
            stock_total__lte=F("reorder_level"),
        )
    elif stock == "out":
        qs = qs.filter(stock_total__lte=0)

    # Price filtering uses the same default variant price shown in the list.
    def parse_price(value):
        if not value:
            return None
        try:
            price = Decimal(value)
        except (InvalidOperation, TypeError, ValueError):
            return None
        return price if price.is_finite() and price >= 0 else None

    min_price = parse_price(request.GET.get("min_price", "").strip())
    max_price = parse_price(request.GET.get("max_price", "").strip())

    if min_price is not None or max_price is not None:
        qs = qs.annotate(
            filter_selling_price=Subquery(
                ProductVariant.objects.filter(
                    product_id=OuterRef("pk"),
                    is_default=True,
                ).values("selling_price")[:1]
            )
        )
        if min_price is not None:
            qs = qs.filter(filter_selling_price__gte=min_price)
        if max_price is not None:
            qs = qs.filter(filter_selling_price__lte=max_price)

    return qs.order_by("name")


def _sort_product_queryset(request, queryset):
    """
    Apply an approved product-list sort before pagination.
    """

    sort_options = {
        "name": "name",
        "category": "category__name",
        "brand": "brand__name",
        "price": "default_selling_price",
        "cost": "default_cost_price",
        "stock": "stock_total",
    }

    sort_key = request.GET.get("sort", "name")
    direction = request.GET.get("direction", "asc")

    if sort_key not in sort_options or (
        sort_key == "cost" and not request.user.has_perm("accounts.view_cost_price")
    ):
        sort_key = "name"

    if direction not in ("asc", "desc"):
        direction = "asc"

    # Sort by the default variant's prices, not by arbitrary variants.
    if sort_key in ("price", "cost"):
        queryset = queryset.annotate(
            default_selling_price=Subquery(
                ProductVariant.objects.filter(
                    product_id=OuterRef("pk"),
                    is_default=True,
                ).values("selling_price")[:1]
            ),
            default_cost_price=Subquery(
                ProductVariant.objects.filter(
                    product_id=OuterRef("pk"),
                    is_default=True,
                ).values("cost_price")[:1]
            ),
        )

    field = sort_options[sort_key]

    ordering = (
        F(field).desc(nulls_last=True)
        if direction == "desc"
        else F(field).asc(nulls_last=True)
    )

    queryset = queryset.order_by(ordering, "name", "pk")

    return queryset, sort_key, direction


@access_required(VIEW)
def product_list(request):
    from apps.core.lifecycle import annotate_usage
    qs = annotate_usage(_filtered_product_queryset(request))
    qs, sort_key, sort_direction = _sort_product_queryset(request, qs)
    stock = request.GET.get("stock")
    columns = [
        Column("Image", "image", "image", "center"),
        Column("SKU", "default_variant.sku", "badge"), Column("Product", "name", "link", link="catalog:product_detail"),
               Column("Category", "category.name"), Column("Brand", "brand.name"),
               Column("Price", "default_variant.selling_price", "money", "end")]
    if request.user.has_perm("accounts.view_cost_price"):
        columns.append(Column("Cost", "default_variant.cost_price", "money", "end"))
    columns += [
        Column("Expiry tracking", "track_expiry", "setting", "center"),
        Column("Tax type", "get_tax_type_display", "tax_type", "center"),
        Column("Senior/PWD 20%", "is_sc_pwd_20_eligible", "setting", "center"),
        Column("BNPC 5%", "is_bnpc_5_eligible", "setting", "center"),
        Column("Stock", "stock_total", "stock", "end", suffix="base_unit.abbreviation"),
        Column("Status", "is_active", "bool"),
    ]
        # Configure sortable Product List columns.
    sortable_columns = {
        "name": "name",
        "category.name": "category",
        "brand.name": "brand",
        "default_variant.selling_price": "price",
        "stock_total": "stock",
    }

    if request.user.has_perm("accounts.view_cost_price"):
        sortable_columns["default_variant.cost_price"] = "cost"

    for column in columns:
        sort_key_for_column = sortable_columns.get(column.attr)

        if not sort_key_for_column:
            continue

        params = request.GET.copy()
        params.pop("page", None)

        if sort_key == sort_key_for_column:
            next_direction = (
                "desc" if sort_direction == "asc" else "asc"
            )
        else:
            next_direction = "asc"

        params["sort"] = sort_key_for_column
        params["direction"] = next_direction

        column.sort_url = f"?{params.urlencode()}"

        column.sort_direction = (
            sort_direction
            if sort_key == sort_key_for_column
            else ""
        )
    manage = _can_manage(request)
    
    # categories = Category.objects.order_by("name").values("id", "name")
    selected_category_ids = [
        value
        for value in request.GET.getlist("category")
        if value.isdigit()
    ]

    selected_subcategory_ids = [
        value
        for value in request.GET.getlist("subcategory")
        if value.isdigit()
    ]

    selected_brand_ids = [
        value
        for value in request.GET.getlist("brand")
        if value.isdigit()
    ]
    
    brands = Brand.objects.order_by("name").values(
        "id",
        "name",
    )
        
    categories = Category.objects.order_by("name").values(
        "id",
        "name",
    )

    subcategories = Subcategory.objects.select_related(
        "category"
    ).order_by(
        "category__name",
        "name",
    ).values(
        "id",
        "name",
        "category_id",
    )
    
    return render_list(
        request, qs, 
        categories=categories,
        selected_category_ids=selected_category_ids,
        subcategories=subcategories,
        brands=brands,
        selected_brand_ids=selected_brand_ids,
        selected_subcategory_ids=selected_subcategory_ids,
        template_name="catalog/product_list.html",
        can_manage_products=manage,
        bulk_status_url=reverse("catalog:product_bulk_status"),
        current_url=request.get_full_path(),
        title="Products", icon="fa-box-open",
        search_placeholder="Search name, SKU, barcode or brand",
        create_url=reverse("catalog:product_create") if manage else None, create_label="Add product",
        toolbar=(
            [
                {
                    "url": "catalog:product_import",
                    "icon": "fa-file-import",
                    "label": "Import",
                    "class": "btn-outline-primary",

                },
                {
                    "url": "catalog:product_cleanup",
                    "icon": "fa-trash-can",
                    "label": "Product Cleanup",
                    "class": "btn-outline-danger",

                },
                {
                    "url": "catalog:product_export",
                    "icon": "fa-file-export",
                    "label": "Export",
                    "class": "btn-outline-success",
                    "dropdown": [
                        {
                            "url": "catalog:product_export",
                            "icon": "fa-file-csv",
                            "label": "Export CSV",
                            "query": f"?{request.GET.copy().urlencode()}&format=csv" if request.GET else "?format=csv",
                        },
                        {
                            "url": "catalog:product_export",
                            "icon": "fa-file-excel",
                            "label": "Export Excel",
                            "query": f"?{request.GET.copy().urlencode()}&format=xlsx" if request.GET else "?format=xlsx",
                        },
                        {
                            "url": "catalog:product_export_pdf",
                            "icon": "fa-file-pdf",
                            "label": "Print PDF",
                            "query": f"?{request.GET.urlencode()}" if request.GET else "",
                        },
                    ],
                },
            ]
            if manage else []
        ),
        filters=[
            choice_filter(request, "category", "All categories", Category.objects.values_list("pk", "name")),
            {
                "name": "subcategory",
                "label": "All subcategories",
                "selected": "",
                "options": [],
            },
            {
                "name": "brand",
                "label": "All brands",
                "selected": "",
                "options": [],
            },
            {
                "name": "price_range",
                "min_value": request.GET.get("min_price", ""),
                "max_value": request.GET.get("max_price", ""),
            },
            {"name": "stock", "label": "All stock levels", "selected": stock or "",
            "options": [("in", "In stock"), ("low", "Low stock"), ("out", "Out of stock")]},
            {"name": "expiry_tracking", "label": "All expiry settings",
            "selected": request.GET.get("expiry_tracking", ""),
            "options": [("tracked", "Expiry-tracked"), ("not_tracked", "Not expiry-tracked")]},
            {"name": "batch_tracking", "label": "All batch settings",
            "selected": request.GET.get("batch_tracking", ""),
            "options": [("tracked", "Batch-tracked"), ("not_tracked", "Not batch-tracked")]},
            {"name": "tax_type", "label": "All tax types",
            "selected": request.GET.get("tax_type", ""),
            "options": list(Product.TaxType.choices)},
            {"name": "sc_pwd_eligible", "label": "All Senior/PWD eligibility",
            "selected": request.GET.get("sc_pwd_eligible", ""),
            "options": [("yes", "Eligible"), ("no", "Not eligible")]},
            {"name": "bnpc_eligible", "label": "All BNPC eligibility",
            "selected": request.GET.get("bnpc_eligible", ""),
            "options": [("yes", "Eligible"), ("no", "Not eligible")]},
            {"name": "status", "label": "Active only", "selected": request.GET.get("status", ""),
            "options": [("archived", "Inactive only"), ("all", "All products")]},
            ],
        columns=columns, actions=[
            {"label": "View", "url": "catalog:product_detail", "icon": "fa-eye"},
            {"label": "Edit", "url": "catalog:product_edit", "icon": "fa-pen", "perm": MANAGE},
        ],
        empty_text="No products match. Run: python manage.py seed_products for sample data.",
    )


# ================================================================== product cleanup

@access_required(MANAGE)
def product_cleanup(request):
    """
    Display products and their permanent deletion eligibility.
    """
    qs = _product_queryset(request)

    # Search products by name, brand, SKU, or barcode.
    q = request.GET.get("q", "").strip()

    if q:
        qs = qs.filter(
            Q(name__icontains=q)
            | Q(brand__name__icontains=q)
            | Q(
                pk__in=ProductVariant.objects.filter(
                    Q(sku__icontains=q)
                    | Q(barcodes__code__icontains=q)
                ).values("product_id")
            )
        )

    qs = qs.order_by("name")

    # Check eligibility before filtering and pagination.
    all_products = list(qs)
    checks = get_product_deletion_checks(all_products)

    for product in all_products:
        product.deletion_check = checks[product.pk]

    # Apply eligibility filter.
    eligibility = request.GET.get("eligibility", "all")

    if eligibility == "safe":
        all_products = [
            product for product in all_products
            if product.deletion_check.can_delete
        ]
    elif eligibility == "protected":
        all_products = [
            product for product in all_products
            if not product.deletion_check.can_delete
        ]
    else:
        eligibility = "all"

    # Paginate after filtering.
    per_page = request.GET.get("per_page", "25")

    if per_page not in {"10", "25", "50", "100"}:
        per_page = "25"

    paginator = Paginator(all_products, int(per_page))
    page_obj = paginator.get_page(request.GET.get("page"))
    
    products = list(page_obj.object_list)

    return render(
        request,
        "catalog/product_cleanup.html",
        {
            "products": products,
            "page_obj": page_obj,
            "search_query": q,
            "eligible_count": sum(
                1 for product in products
                if product.deletion_check.can_delete
            ),
            "blocked_count": sum(
                1 for product in products
                if not product.deletion_check.can_delete
            ),
            "eligibility": eligibility,
            "per_page": per_page,
        },
    )


# ================================================================== product cleanup confirmation

@access_required(MANAGE)
@require_POST
def product_cleanup_confirm(request):
    """
    Review selected products and recheck deletion eligibility.
    No products are deleted here.
    """
    selected_ids = list(dict.fromkeys(
        request.POST.getlist("selected_products")
    ))

    if not selected_ids:
        messages.warning(request, "Please select at least one product.")
        return redirect("catalog:product_cleanup")

    # Validate IDs before querying.
    if not all(value.isdigit() for value in selected_ids):
        messages.error(request, "Invalid product selection.")
        return redirect("catalog:product_cleanup")

    products = list(
        _product_queryset(request).filter(
            pk__in=selected_ids
        ).order_by("name")
    )

    checks = get_product_deletion_checks(products)

    eligible_products = []
    protected_products = []

    for product in products:
        product.deletion_check = checks[product.pk]

        if product.deletion_check.can_delete:
            eligible_products.append(product)
        else:
            protected_products.append(product)

    missing_count = len(selected_ids) - len(products)

    return render(
        request,
        "catalog/product_cleanup_confirm.html",
        {
            "eligible_products": eligible_products,
            "protected_products": protected_products,
            "missing_count": missing_count,
            "selected_count": len(selected_ids),
        },
    )
    

# ================================================================== product cleanup execution

@access_required(MANAGE)
@require_POST
def product_cleanup_execute(request):
    """
    Permanently delete selected products that remain eligible.

    The deletion service independently rechecks eligibility
    before deleting each product.
    """
    selected_ids = list(dict.fromkeys(
        request.POST.getlist("selected_products")
    ))

    if not selected_ids:
        messages.warning(request, "No products were selected for deletion.")
        return redirect("catalog:product_cleanup")

    if not all(value.isdigit() for value in selected_ids):
        messages.error(request, "Invalid product selection.")
        return redirect("catalog:product_cleanup")

    # Respect the existing catalog queryset and visibility rules.
    products = list(
        _product_queryset(request)
        .filter(pk__in=selected_ids)
        .order_by("name")
    )

    if not products:
        messages.warning(
            request,
            "None of the selected products could be found."
        )
        return redirect("catalog:product_cleanup")

    deleted_count = 0
    skipped_count = 0
    skipped_details = []

    for product in products:
        scoped = Product.objects.filter(business_entity_id=product.business_entity_id)
        result = permanently_delete_product(product.pk, products=scoped)

        if result.deleted:
            deleted_count += 1
        else:
            skipped_count += 1

            reasons = "; ".join(result.reasons) or (
                "The product is no longer eligible for deletion."
            )

            skipped_details.append(
                f"{product.name}: {reasons}"
            )

    if deleted_count:
        messages.success(
            request,
            f"{deleted_count} product(s) permanently deleted."
        )

    if skipped_count:
        messages.warning(
            request,
            f"{skipped_count} product(s) were not deleted because "
            "they are no longer eligible."
        )

        for detail in skipped_details:
            messages.warning(request, detail)

    missing_count = len(selected_ids) - len(products)

    if missing_count:
        messages.warning(
            request,
            f"{missing_count} selected product(s) could not be found."
        )

    return redirect("catalog:product_cleanup")


def _price_snapshot(variant):
    if variant is None:
        return {}
    return {"selling_price": variant.selling_price, "wholesale_price": variant.wholesale_price,
            "cost_price": variant.cost_price}


def _product_form(request, product):
    old = audit.snapshot(product, PRODUCT_FIELDS) if product else {}
    old_prices = _price_snapshot(product.default_variant) if product else {}
    instance = product if product is not None else Product(business_entity_id=_business_id(request))
    form = ProductForm(request.POST or None, request.FILES or None, instance=instance, user=request.user)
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
    return render(request, "catalog/product_form.html", {
        "form": form, "back_url": reverse("catalog:product_detail", args=[product.pk]) if product else reverse("catalog:product_list"),
        "title": f"Edit product: {product.name}" if product else "Add product",
        "subtitle": "Stock is counted in the base unit. Prices are per selling unit; cost is per base unit.",
    })


@access_required(MANAGE)
def product_create(request):
    return _product_form(request, None)


@access_required(MANAGE)
def product_edit(request, pk):
    return _product_form(request, get_object_or_404(_products(request), pk=pk))


@access_required(MANAGE)
@require_POST
def product_toggle(request, pk):
    product = get_object_or_404(_products(request), pk=pk)
    old = {"is_active": product.is_active}
    from apps.core.lifecycle import blocked
    if blocked(request, product):
        return redirect("catalog:product_detail", pk=pk)
    product.is_active = not product.is_active
    product.save(update_fields=["is_active", "updated_at"])
    product.variants.filter(is_default=True).update(is_active=product.is_active)
    audit.record(Action.UPDATE, "catalog", request=request, instance=product, old=old,
                 new={"is_active": product.is_active}, message=f"Product '{product.name}' {'restored' if product.is_active else 'archived'}")
    messages.success(request, f"'{product.name}' was {'restored' if product.is_active else 'archived'}.")
    return redirect("catalog:product_detail", pk=pk)


@access_required(MANAGE)
@require_POST
def product_bulk_status(request):
    """Archive or restore selected products without deleting their history."""
    action = request.POST.get("action")
    if action not in {"archive", "restore"}:
        messages.error(request, "Choose a valid bulk action.")
        return redirect("catalog:product_list")

    raw_ids = request.POST.getlist("product_ids")
    selected_ids = list(dict.fromkeys(
        int(value) for value in raw_ids if value.isdigit()
    ))
    if not selected_ids:
        messages.warning(request, "Select at least one product.")
        return redirect(request.POST.get("next_url") or reverse("catalog:product_list"))
    if len(selected_ids) > 500:
        messages.error(request, "You can update up to 500 products at a time.")
        return redirect(request.POST.get("next_url") or reverse("catalog:product_list"))

    target_status = action == "restore"
    from apps.core.lifecycle import annotate_usage
    products = list(annotate_usage(_products(request).filter(pk__in=selected_ids)).order_by("pk"))
    if not target_status and any(p.is_active and p.usage_reason for p in products):
        messages.error(request, "Selection includes products still in use. No products were archived.")
        return redirect("catalog:product_list")
    if not products:
        messages.warning(request, "No selected products were found.")
        return redirect(request.POST.get("next_url") or reverse("catalog:product_list"))

    changed = 0
    with transaction.atomic():
        for product in products:
            if product.is_active == target_status:
                continue
            old = {"is_active": product.is_active}
            product.is_active = target_status
            product.save(update_fields=["is_active", "updated_at"])
            product.variants.filter(is_default=True).update(is_active=target_status)
            audit.record(
                Action.UPDATE,
                "catalog",
                request=request,
                instance=product,
                old=old,
                new={"is_active": target_status},
                message=f"Product '{product.name}' {'restored' if target_status else 'archived'} (bulk action)",
            )
            changed += 1

    label = "restored" if target_status else "archived"
    if changed:
        messages.success(request, f"{changed} product(s) {label}.")
    else:
        messages.info(request, f"No products needed to be {label}.")

    next_url = request.POST.get("next_url", "")
    if not next_url.startswith("/") or next_url.startswith("//"):
        next_url = reverse("catalog:product_list")
    return redirect(next_url)


@access_required(VIEW)
def product_detail(request, pk):
    from apps.inventory.selectors import product_stock_rows, recent_movements

    product = get_object_or_404(_products(request).select_related("category", "subcategory", "brand", "base_unit",
                                                               "purchase_unit", "selling_unit"), pk=pk)
    from apps.core.lifecycle import annotate_usage
    variants = annotate_usage(product.variants.prefetch_related("barcodes"))
    return render(request, "catalog/product_detail.html", {
        "product": product, "variants": variants,
        "conversions": product.unit_conversions.select_related("from_unit", "to_unit"),
        "stock_rows": product_stock_rows(product), "movements": recent_movements(product),
        "can_manage": _can_manage(request), "can_cost": request.user.has_perm("accounts.view_cost_price"),
        "can_inventory": request.user.has_perm("accounts.view_inventory"),
    })



# ================================================================== product category/subcategory API

@access_required(MANAGE)
@require_GET
def api_category_subcategories(request, category_id):
    """
    Return active subcategories belonging to a selected category.
    """
    subcategories = Subcategory.objects.filter(
        category_id=category_id,
        is_active=True,
    ).order_by("name").values("id", "name")

    return JsonResponse({
        "results": list(subcategories)
    })
    
    

# ================================================================== variants and barcodes
@access_required(MANAGE)
def variant_create(request, pk):
    product = get_object_or_404(_products(request), pk=pk)
    form = VariantForm(request.POST or None, request.FILES or None, product=product, user=request.user,
                       initial={"selling_price": product.default_variant.selling_price if product.default_variant else 0})
    if request.method == "POST" and form.is_valid():
        variant = form.save()
        audit.record(Action.CREATE, "catalog", request=request, instance=variant,
                     new=audit.snapshot(variant, ["name", "sku", "selling_price"]), message="Variant created")
        messages.success(request, f"Variant '{variant.name}' added (SKU {variant.sku}).")
        return redirect("catalog:product_detail", pk=product.pk)
    return render(request, "catalog/variant_form.html", {
        "form": form, "product": product, "variant": None,
        "title": f"Add variant to {product.name}", "submit_label": "Add variant",
        "back_url": reverse("catalog:product_detail", args=[product.pk]),
    })


@access_required(MANAGE)
def variant_edit(request, pk):
    variant = get_object_or_404(_variants(request).select_related("product"), pk=pk)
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
    return render(request, "catalog/variant_form.html", {
        "form": form, "product": variant.product, "variant": variant,
        "title": f"Edit variant: {variant.display_name}", "submit_label": "Save variant",
        "back_url": reverse("catalog:product_detail", args=[variant.product_id]),
    })


@access_required(MANAGE)
@require_POST
def variant_toggle(request, pk):
    variant = get_object_or_404(_variants(request), pk=pk)
    if variant.is_default:
        messages.error(request, "The default variant follows the product. Archive the product instead.")
    else:
        from apps.core.lifecycle import blocked
        if blocked(request, variant):
            return redirect("catalog:product_detail", pk=variant.product_id)
        variant.is_active = not variant.is_active
        variant.save(update_fields=["is_active", "updated_at"])
        messages.success(request, f"Variant '{variant.name}' is now {'active' if variant.is_active else 'inactive'}.")
    return redirect("catalog:product_detail", pk=variant.product_id)


@access_required(MANAGE)
def barcode_create(request, pk):
    variant = get_object_or_404(_variants(request).select_related("product"), pk=pk)
    form = BarcodeForm(request.POST or None, instance=ProductBarcode(variant=variant))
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
    barcode = get_object_or_404(ProductBarcode.objects.select_related("variant"), pk=pk,
                                variant__product__business_entity_id=_business_id(request))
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
    variant = get_object_or_404(_variants(request).select_related("product"), pk=pk)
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
        result = importer.import_products(form.cleaned_data["file"], business_entity_id=_business_id(request))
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


def _product_export_data(request):
    """
    Build export rows using the same fields displayed in Product List.
    Cost is included only for users with the dedicated cost-price permission.
    """
    qs = _filtered_product_queryset(request)
    qs, _, _ = _sort_product_queryset(request, qs)
    if request.GET.get("selection") == "selected":
        selected_ids = [value for value in request.GET.getlist("product_ids") if value.isdigit()]
        if not selected_ids:
            return HttpResponseBadRequest("Select at least one product to export."), None, None
        qs = qs.filter(pk__in=set(selected_ids))

    can_view_cost = request.user.has_perm("accounts.view_cost_price")
    headers = ["Image", "SKU", "Product", "Category", "Brand", "Price"]
    if can_view_cost:
        headers.append("Cost")
    headers.extend([
        "Expiry tracking", "Tax type", "Senior/PWD 20%", "BNPC 5%",
        "Stock", "Status",
    ])

    rows = []
    for product in qs:
        variant = product.default_variant
        values = [
            product.image.name if product.image else "",
            variant.sku if variant else "",
            product.name,
            product.category.name if product.category else "",
            product.brand.name if product.brand else "",
            variant.selling_price if variant else "",
        ]
        if can_view_cost:
            values.append(variant.cost_price if variant else "")
        values.extend([
            "On" if product.track_expiry else "Off",
            product.get_tax_type_display(),
            "Yes" if product.is_sc_pwd_20_eligible else "No",
            "Yes" if product.is_bnpc_5_eligible else "No",
            f"{product.stock_total:,.3f} {product.base_unit.abbreviation if product.base_unit else ''}".strip(),
            "Active" if product.is_active else "Archived",
        ])
        rows.append(values)

    return headers, rows, qs


@access_required(MANAGE)
def product_export(request):
    headers, rows, error_or_qs = _product_export_data(request)
    if isinstance(headers, HttpResponseBadRequest):
        return headers
    fmt = "xlsx" if request.GET.get("format") == "xlsx" else "csv"
    return export_response(fmt, "products", headers, rows, sheet_title="Products")

DEJAVU_FONT_PATH = (
    Path(__file__).resolve().parent
    / "fonts"
    / "DejaVuSans.ttf"
)

if "DejaVuSans" not in pdfmetrics.getRegisteredFontNames():
    pdfmetrics.registerFont(
        TTFont("DejaVuSans", str(DEJAVU_FONT_PATH))
    )
@access_required(MANAGE)
def product_export_pdf(request):
    qs = _filtered_product_queryset(request)
    qs, _, _ = _sort_product_queryset(request, qs)
    if request.GET.get("selection") == "selected":
        selected_ids = [value for value in request.GET.getlist("product_ids") if value.isdigit()]
        if not selected_ids:
            return HttpResponseBadRequest("Select at least one product to export.")
        qs = qs.filter(pk__in=set(selected_ids))
    can_view_cost = request.user.has_perm("accounts.view_cost_price")

    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="products.pdf"'

    page_size = landscape(A4)

    doc = SimpleDocTemplate(
        response,
        pagesize=page_size,
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title="Product Listing",
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "ProductTitle",
        parent=styles["Title"],
        alignment=0,
        fontSize=18,
        leading=22,
        textColor=colors.HexColor("#1e293b"),
        spaceAfter=4,
    )

    info_style = ParagraphStyle(
        "ProductInfo",
        parent=styles["Normal"],
        fontSize=8,
        textColor=colors.HexColor("#64748b"),
    )

    cell_style = ParagraphStyle(
        "ProductCell",
        parent=styles["Normal"],
        fontSize=7,
        leading=9,
    )

    header_style = ParagraphStyle(
        "ProductHeader",
        parent=cell_style,
        textColor=colors.white,
        fontName="Helvetica-Bold",
    )

    story = [
        Paragraph("Product Listing Report", title_style),
        Paragraph(
            f"Generated: {timezone.localtime():%B %d, %Y %I:%M %p}",
            info_style,
        ),
        Paragraph(
            f"Total products: {qs.count()}",
            info_style,
        ),
        Spacer(1, 8),
    ]

    headers = ["Image", "SKU", "Product", "Category", "Brand", "Price"]
    if can_view_cost:
        headers.append("Cost")
    headers.extend([
        "Expiry tracking", "Tax type", "Senior/PWD 20%", "BNPC 5%",
        "Stock", "Status",
    ])

    data = [
        [Paragraph(escape(header), header_style) for header in headers]
    ]

    for product in qs:
        variant = product.default_variant

        thumbnail = "-"
        if product.image:
            try:
                with product.image.open("rb") as image_file:
                    image_data = BytesIO(image_file.read())
                thumbnail = RLImage(
                    image_data,
                    width=10 * mm,
                    height=10 * mm,
                    kind="proportional",
                )
            except (OSError, ValueError):
                pass

        sku = variant.sku if variant else "-"
        price = f"₱{variant.selling_price:,.2f}" if variant else "-"
        row = [
            thumbnail,
            Paragraph(escape(str(sku)), cell_style),
            Paragraph(escape(product.name), cell_style),
            Paragraph(escape(product.category.name if product.category else "-"), cell_style),
            Paragraph(escape(product.brand.name if product.brand else "-"), cell_style),
            price,
        ]

        if can_view_cost:
            cost = f"₱{variant.cost_price:,.2f}" if variant else "-"
            row.append(cost)

        row.extend([
            "On" if product.track_expiry else "Off",
            Paragraph(escape(product.get_tax_type_display()), cell_style),
            "Yes" if product.is_sc_pwd_20_eligible else "No",
            "Yes" if product.is_bnpc_5_eligible else "No",
            f"{product.stock_total:,.3f} {product.base_unit.abbreviation if product.base_unit else ''}".strip(),
            "Active" if product.is_active else "Archived",
        ])
        data.append(row)

    if len(data) == 1:
        story.append(
            Paragraph(
                "No products match the selected filters.",
                styles["Normal"],
            )
        )
    else:
        available_width = page_size[0] - 24 * mm

        # Relative widths keep all Product List fields readable on landscape A4.
        widths = [12, 20, 42, 27, 22, 22]
        if can_view_cost:
            widths.append(22)
        widths.extend([20, 25, 24, 20, 27, 20])

        scale = available_width / sum(widths)
        col_widths = [width * scale for width in widths]

        table = Table(
            data,
            colWidths=col_widths,
            repeatRows=1,
            hAlign="LEFT",
        )

        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#263449")),
            ("FONTNAME", (0, 0), (-1, -1), "DejaVuSans"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#dce2e8")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
                colors.white,
                colors.HexColor("#f6f8fa"),
            ]),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))

        story.append(table)

    def add_page_number(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawRightString(
            page_size[0] - 12 * mm,
            8 * mm,
            f"Page {document.page}",
        )
        canvas.restoreState()

    doc.build(
        story,
        onFirstPage=add_page_number,
        onLaterPages=add_page_number,
    )

    return response


# ================================================================== JSON search (used by line editors)
@access_any("accounts.manage_purchases", "accounts.manage_inventory", "accounts.receive_stock",
            "accounts.use_pos", "accounts.manage_sales_returns")
def api_variant_search(request):
    unit_kind = request.GET.get("unit", "base")
    results = []
    for v in search_variants(request.GET.get("q", ""), limit=12, products=_products(request)):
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
