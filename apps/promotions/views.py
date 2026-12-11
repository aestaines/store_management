import csv
from django.http import HttpResponse
from django.db import transaction
from django.contrib import messages
from django.utils import timezone

from io import BytesIO

from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from apps.audit_logs import services as audit

from django.db.models import (
    Count,
    Exists,
    OuterRef,
    Q,
    Sum,
    F,
    Value,
    DecimalField,
    ExpressionWrapper,
    Subquery,
)
from django.db.models.functions import Coalesce

from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from django.utils.dateparse import parse_date

from apps.sales.models import SaleItem
from apps.stores.models import Store

from apps.core.crud import (
    apply_search,
    delete_with_audit,
    model_form_view,
    render_list,
)
from apps.core.decorators import access_required
from apps.core.scope import scoped_store_id
from apps.core.tables import Column, choice_filter

from .forms import PromotionForm
from .models import Promotion

VIEW = "accounts.view_products"
MANAGE = "accounts.manage_products"

PROMOTION_FIELDS = [
    "name",
    "description",
    "discount_type",
    "discount_value",
    "starts_on",
    "ends_on",
    "is_active",
]


def _can_manage(request):
    return request.user.has_perm(MANAGE)



def _edit_actions():
    return [
        {
            "label": "View",
            "url": "promotions:detail",
            "icon": "fa-eye",
        },
        {
            "label": "Edit",
            "url": "promotions:edit",
            "icon": "fa-pen",
            "perm": MANAGE,
            "when": "can_manage",
        },
        {
            "label": "Activate",
            "url": "promotions:toggle_status",
            "icon": "fa-toggle-on",
            "post": True,
            "perm": MANAGE,
            "confirm": "Activate this promotion?",
            "when": "can_manage_inactive",
        },
        {
            "label": "Deactivate",
            "url": "promotions:toggle_status",
            "icon": "fa-toggle-off",
            "post": True,
            "perm": MANAGE,
            "confirm": "Deactivate this promotion?",
            "when": "can_manage_active",
        },
        {
            "label": "Delete",
            "url": "promotions:delete",
            "icon": "fa-trash",
            "post": True,
            "perm": MANAGE,
            "class": "btn-outline-danger",
            "confirm": "Delete this promotion?",
            "when": "can_manage",
        },
    ]


@access_required(VIEW)
def promotion_list(request):
    manageable = _manageable_promotions(request.user).filter(
        pk=OuterRef("pk")
    )

    manageable_active = manageable.filter(is_active=True)
    manageable_inactive = manageable.filter(is_active=False)

    qs = _visible_promotions(request.user).annotate(
        product_count=Count("products", distinct=True),
        store_count=Count("stores", distinct=True),
        can_manage=Exists(manageable),
        can_manage_active=Exists(manageable_active),
        can_manage_inactive=Exists(manageable_inactive),
    )

    qs = apply_search(qs, request.GET.get("q"), ["name", "description"])

    status = request.GET.get("status")

    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "inactive":
        qs = qs.filter(is_active=False)

    scope = request.GET.get("scope")

    if scope == "global":
        qs = qs.filter(stores__isnull=True)
    elif scope == "specific":
        qs = qs.filter(stores__isnull=False)

    return render_list(
        request,
        qs.distinct(),
        title="Promotions",
        icon="fa-tags",
        toolbar=[
            {
                "label": "Promotion Report",
                "url": "promotions:report",
                "icon": "fa-chart-line",
            },
        ],
        search_placeholder="Search promotions",
        create_url=reverse("promotions:create") if _can_manage(request) else None,
        create_label="Create promotion",
        filters=[
            choice_filter(
                request,
                "status",
                "Any status",
                [
                    ("active", "Active"),
                    ("inactive", "Inactive"),
                ],
            ),
            choice_filter(
                request,
                "scope",
                "All store scopes",
                [
                    ("global", "Global"),
                    ("specific", "Selected stores"),
                ],
            ),
        ],
        columns=[
            Column("Promotion", "name"),
            Column("Discount", "discount_value", "discount"),
            Column("Products", "product_count", align="end"),
            Column("Applies To", "store_scope_label"),
            # Column("Stores", "store_count", align="end"),
            Column("Starts", "starts_on", "date"),
            Column("Ends", "ends_on", "date"),
            Column("Status", "display_status", "promotion_status"),
            
        ],
        actions=_edit_actions(),
        empty_text="No promotions found. Create your first promotion.",
        
    )

@access_required(VIEW)
def promotion_detail(request, pk):
    promotion = get_object_or_404(
        _visible_promotions(request.user).prefetch_related(
            "products",
            "stores",
        ),
        pk=pk,
    )

    return render(request, "promotions/promotion_detail.html", {
        "promotion": promotion,
        "can_manage": _can_manage(request),
    })
    
@access_required(MANAGE)
def promotion_create(request):
    return model_form_view(
        request,
        PromotionForm,
        None,
        module="promotions",
        fields=PROMOTION_FIELDS,
        label="Promotion",
        success_url=reverse("promotions:list"),
        title="Create promotion",
        back_url=reverse("promotions:list"),
        submit_label="Save promotion",
        subtitle="Leave stores empty to create a promotion available in all stores.",
        user=request.user,
    )
    

@access_required(VIEW)
def promotion_detail(request, pk):
    promotion = get_object_or_404(
        _visible_promotions(request.user).prefetch_related(
            "products",
            "stores",
        ),
        pk=pk,
    )

    return render(
        request,
        "promotions/promotion_detail.html",
        {
            "promotion": promotion,
        },
    )


@access_required(MANAGE)
def promotion_edit(request, pk):
    promotion = get_object_or_404(
        _manageable_promotions(request.user),
        pk=pk,
    )

    return model_form_view(
        request,
        PromotionForm,
        promotion,
        module="promotions",
        fields=PROMOTION_FIELDS,
        label="Promotion",
        success_url=reverse("promotions:list"),
        title=f"Edit promotion: {promotion.name}",
        back_url=reverse("promotions:list"),
        submit_label="Save changes",
        user=request.user,
    )


@access_required(MANAGE)
@require_POST
def promotion_delete(request, pk):
    promotion = get_object_or_404(
        _manageable_promotions(request.user),
        pk=pk,
    )

    delete_with_audit(
        request,
        promotion,
        module="promotions",
        label="Promotion",
        fields=PROMOTION_FIELDS,
    )

    return redirect("promotions:list")

def _visible_promotions(user):
    qs = Promotion.objects.all()
    store_id = scoped_store_id(user)

    if store_id:
        qs = qs.filter(
            Q(stores__isnull=True) |
            Q(stores__pk=store_id)
        )

    return qs.distinct()


def _manageable_promotions(user):
    qs = Promotion.objects.all()
    store_id = scoped_store_id(user)

    if store_id:
        through = Promotion.stores.through

        other_store_links = through.objects.filter(
            promotion_id=OuterRef("pk")
        ).exclude(
            store_id=store_id
        )

        qs = (
            qs.filter(stores__pk=store_id)
            .annotate(
                has_other_stores=Exists(other_store_links)
            )
            .filter(has_other_stores=False)
        )

    return qs.distinct()


@access_required(MANAGE)
@require_POST
def promotion_toggle_status(request, pk):
    promotion = get_object_or_404(
        _manageable_promotions(request.user),
        pk=pk,
    )

    old = audit.snapshot(promotion, PROMOTION_FIELDS)

    with transaction.atomic():
        promotion.is_active = not promotion.is_active
        promotion.save()

        new = audit.snapshot(promotion, PROMOTION_FIELDS)
        old_values, new_values = audit.changed_fields(old, new)

        if new_values:
            status = "activated" if promotion.is_active else "deactivated"

            audit.record(
                audit.Action.UPDATE,
                "promotions",
                request=request,
                instance=promotion,
                old=old_values,
                new=new_values,
                message=f"Promotion '{promotion.name}' {status}",
            )

    status_message = "activated" if promotion.is_active else "deactivated"

    messages.success(
        request,
        f"Promotion '{promotion.name}' was {status_message} successfully."
    )

    return redirect("promotions:list")



@access_required(VIEW)
def promotion_report(request):
    from django.db.models import DecimalField

    today = timezone.localdate()
    store_id = scoped_store_id(request.user)

    qs = _visible_promotions(request.user).annotate(
        transaction_count=Count(
            "sale_items__sale",
            distinct=True,
        ),
        products_sold=Count(
            "sale_items__variant__product",
            distinct=True,
        ),
        quantity_sold=Coalesce(
            Sum("sale_items__quantity"),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=3),
        ),
        returned_quantity=Coalesce(
            Sum("sale_items__returned_quantity"),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=3),
        ),
        discounts_granted=Coalesce(
            Sum("sale_items__promotion_discount_amount"),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=2),
        ),
        sales_generated=Coalesce(
            Sum(
                ExpressionWrapper(
                    F("sale_items__net_amount")
                    - F("sale_items__refunded_net"),
                    output_field=DecimalField(
                        max_digits=18,
                        decimal_places=2,
                    ),
                )
            ),
            Value(0),
            output_field=DecimalField(max_digits=18, decimal_places=2),
        ),
    )

    # Date filters
    date_from = parse_date(request.GET.get("from", ""))
    date_to = parse_date(request.GET.get("to", ""))

    if date_from:
        qs = qs.filter(
            sale_items__sale__created_at__date__gte=date_from
        )

    if date_to:
        qs = qs.filter(
            sale_items__sale__created_at__date__lte=date_to
        )

    # Store filter
    selected_store = request.GET.get("store")

    if selected_store:
        qs = qs.filter(
            Q(stores__isnull=True) |
            Q(stores__pk=selected_store)
        )

    # Promotion status filter
    selected_status = request.GET.get("status")

    if selected_status == "active":
        qs = qs.filter(
            is_active=True,
            starts_on__lte=today,
            ends_on__gte=today,
        )
    elif selected_status == "scheduled":
        qs = qs.filter(
            is_active=True,
            starts_on__gt=today,
        )
    elif selected_status == "expired":
        qs = qs.filter(
            is_active=True,
            ends_on__lt=today,
        )
    elif selected_status == "inactive":
        qs = qs.filter(is_active=False)

    # Promotion search
    qs = apply_search(
        qs,
        request.GET.get("q"),
        ["name", "description"],
    )

    qs = qs.order_by("name").distinct()

    # Store filter choices
    stores = Store.objects.filter(is_active=True).order_by("name")

    if store_id:
        stores = stores.filter(pk=store_id)

    store_choices = [
        (str(store.pk), store.name)
        for store in stores
    ]

    # Summary
    visible = _visible_promotions(request.user)

    summary = [
        ("Total Promotions", visible.count()),
        (
            "Active",
            visible.filter(
                is_active=True,
                starts_on__lte=today,
                ends_on__gte=today,
            ).count(),
        ),
        (
            "Scheduled",
            visible.filter(
                is_active=True,
                starts_on__gt=today,
            ).count(),
        ),
        (
            "Expired",
            visible.filter(
                is_active=True,
                ends_on__lt=today,
            ).count(),
        ),
        (
            "Inactive",
            visible.filter(is_active=False).count(),
        ),
    ]

    return render_list(
        request,
        qs,
        title="Promotion Report",
        icon="fa-chart-line",
        toolbar=[
                {
                    "label": "Export",
                    "icon": "fa-download",
                    "dropdown": [
                        {
                            "label": "Export CSV",
                            "url": "promotions:report_csv",
                            "icon": "fa-file-csv",
                        },
                        {
                            "label": "Export Excel",
                            "url": "promotions:report_excel",
                            "icon": "fa-file-excel",
                        },
                        {
                            "label": "Export PDF",
                            "url": "promotions:report_pdf",
                            "icon": "fa-file-pdf",
                        },
                    ],
                    "query": f"?{request.GET.urlencode()}" if request.GET else "",
                },
        ],
        # toolbar=[
        #     {
        #         "label": "Export CSV",
        #         "url": "promotions:report_csv",
        #         "icon": "fa-file-csv",
        #         "query": f"?{request.GET.urlencode()}" if request.GET else "",
        #     },
        #     {
        #         "label": "Export Excel",
        #         "url": "promotions:report_excel",
        #         "icon": "fa-file-excel",
        #         "query": f"?{request.GET.urlencode()}" if request.GET else "",
        #     },
        #     {
        #         "label": "Export PDF",
        #         "url": "promotions:report_pdf",
        #         "icon": "fa-file-pdf",
        #         "query": f"?{request.GET.urlencode()}" if request.GET else "",
        #     },
        # ],
        search_placeholder="Search promotions",
        filters=[
            choice_filter(
                request,
                "status",
                "All statuses",
                [
                    ("active", "Active"),
                    ("scheduled", "Scheduled"),
                    ("expired", "Expired"),
                    ("inactive", "Inactive"),
                ],
            ),
            choice_filter(
                request,
                "store",
                "All stores",
                store_choices,
            ),
        ],
        date_filters=[
            {
                "name": "from",
                "label": "From",
                "value": request.GET.get("from", ""),
            },
            {
                "name": "to",
                "label": "To",
                "value": request.GET.get("to", ""),
            },
        ],
        summary=summary,
        columns=[
            Column("Promotion", "name"),
            Column("Transactions", "transaction_count", align="end"),
            Column("Products Sold", "products_sold", align="end"),
            Column("Quantity Sold", "quantity_sold", "qty", align="end"),
            Column("Returned Qty", "returned_quantity", "qty", align="end"),
            Column("Discounts Granted", "discounts_granted", "promotion_money", align="end"),
            Column("Sales Generated", "sales_generated", "promotion_money", align="end"),
        ],
        empty_text="No promotion report data found.",
    )




@access_required(VIEW)
def promotion_report_csv(request):
    import csv

    from django.db.models import DecimalField

    today = timezone.localdate()

    qs = _visible_promotions(request.user)

    # Date filters
    date_from = parse_date(request.GET.get("from", ""))
    date_to = parse_date(request.GET.get("to", ""))

    if date_from:
        qs = qs.filter(
            sale_items__sale__created_at__date__gte=date_from
        )

    if date_to:
        qs = qs.filter(
            sale_items__sale__created_at__date__lte=date_to
        )

    # Store filter
    selected_store = request.GET.get("store")

    if selected_store:
        qs = qs.filter(
            Q(stores__isnull=True) |
            Q(stores__pk=selected_store)
        )

    # Status filter
    selected_status = request.GET.get("status")

    if selected_status == "active":
        qs = qs.filter(
            is_active=True,
            starts_on__lte=today,
            ends_on__gte=today,
        )
    elif selected_status == "scheduled":
        qs = qs.filter(is_active=True, starts_on__gt=today)
    elif selected_status == "expired":
        qs = qs.filter(is_active=True, ends_on__lt=today)
    elif selected_status == "inactive":
        qs = qs.filter(is_active=False)

    # Search
    qs = apply_search(
        qs,
        request.GET.get("q"),
        ["name", "description"],
    )

    qs = qs.annotate(
        transaction_count=Count(
            "sale_items__sale",
            distinct=True,
        ),
        products_sold=Count(
            "sale_items__variant__product",
            distinct=True,
        ),
        quantity_sold=Coalesce(
            Sum("sale_items__quantity"),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=3),
        ),
        returned_quantity=Coalesce(
            Sum("sale_items__returned_quantity"),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=3),
        ),
        discounts_granted=Coalesce(
            Sum("sale_items__promotion_discount_amount"),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=2),
        ),
        sales_generated=Coalesce(
            Sum(
                ExpressionWrapper(
                    F("sale_items__net_amount")
                    - F("sale_items__refunded_net"),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                )
            ),
            Value(0),
            output_field=DecimalField(max_digits=18, decimal_places=2),
        ),
    ).order_by("name").distinct()

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        'attachment; filename="promotion_report.csv"'
    )
    response.write("\ufeff")

    writer = csv.writer(response)

    writer.writerow([
        "Promotion",
        "Transactions",
        "Products Sold",
        "Quantity Sold",
        "Returned Quantity",
        "Discounts Granted (PHP)",
        "Sales Generated (PHP)",
    ])

    for promotion in qs:
        writer.writerow([
            promotion.name,
            promotion.transaction_count,
            promotion.products_sold,
            promotion.quantity_sold,
            promotion.returned_quantity,
            promotion.discounts_granted,
            promotion.sales_generated,
        ])

    return response



@access_required(VIEW)
def promotion_report_excel(request):
    import csv

    from django.db.models import DecimalField

    today = timezone.localdate()

    qs = _visible_promotions(request.user)

    # Date filters
    date_from = parse_date(request.GET.get("from", ""))
    date_to = parse_date(request.GET.get("to", ""))

    if date_from:
        qs = qs.filter(
            sale_items__sale__created_at__date__gte=date_from
        )

    if date_to:
        qs = qs.filter(
            sale_items__sale__created_at__date__lte=date_to
        )

    # Store filter
    selected_store = request.GET.get("store")

    if selected_store:
        qs = qs.filter(
            Q(stores__isnull=True) |
            Q(stores__pk=selected_store)
        )

    # Status filter
    selected_status = request.GET.get("status")

    if selected_status == "active":
        qs = qs.filter(
            is_active=True,
            starts_on__lte=today,
            ends_on__gte=today,
        )
    elif selected_status == "scheduled":
        qs = qs.filter(is_active=True, starts_on__gt=today)
    elif selected_status == "expired":
        qs = qs.filter(is_active=True, ends_on__lt=today)
    elif selected_status == "inactive":
        qs = qs.filter(is_active=False)

    # Search
    qs = apply_search(
        qs,
        request.GET.get("q"),
        ["name", "description"],
    )

    qs = qs.annotate(
        transaction_count=Count(
            "sale_items__sale",
            distinct=True,
        ),
        products_sold=Count(
            "sale_items__variant__product",
            distinct=True,
        ),
        quantity_sold=Coalesce(
            Sum("sale_items__quantity"),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=3),
        ),
        returned_quantity=Coalesce(
            Sum("sale_items__returned_quantity"),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=3),
        ),
        discounts_granted=Coalesce(
            Sum("sale_items__promotion_discount_amount"),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=2),
        ),
        sales_generated=Coalesce(
            Sum(
                ExpressionWrapper(
                    F("sale_items__net_amount")
                    - F("sale_items__refunded_net"),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                )
            ),
            Value(0),
            output_field=DecimalField(max_digits=18, decimal_places=2),
        ),
    ).order_by("name").distinct()

    # Create workbook
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Promotion Report"

    headers = [
        "Promotion",
        "Transactions",
        "Products Sold",
        "Quantity Sold",
        "Returned Quantity",
        "Discounts Granted",
        "Sales Generated",
    ]

    worksheet.append(["PROMOTION REPORT"])
    worksheet.merge_cells("A1:G1")

    worksheet["A1"].font = Font(
        bold=True,
        size=16,
        color="FFFFFF",
    )
    worksheet["A1"].fill = PatternFill(
        "solid",
        fgColor="343A40",
    )

    worksheet["A1"].alignment = Alignment(
        horizontal="center",
    )

    worksheet.append([])
    worksheet.append(headers)

    header_row = 3

    for cell in worksheet[header_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="495057")
        cell.alignment = Alignment(horizontal="center")

    # Data
    for promotion in qs:
        worksheet.append([
            promotion.name,
            promotion.transaction_count,
            promotion.products_sold,
            float(promotion.quantity_sold),
            float(promotion.returned_quantity),
            float(promotion.discounts_granted),
            float(promotion.sales_generated),
        ])

    # Formatting
    for row in worksheet.iter_rows(min_row=4, min_col=6, max_col=7):
        for cell in row:
            cell.number_format = '"₱"#,##0.00'

    for row in worksheet.iter_rows(min_row=4, min_col=4, max_col=5):
        for cell in row:
            cell.number_format = '#,##0.000'

    widths = [30, 16, 16, 18, 18, 22, 22]

    for index, width in enumerate(widths, start=1):
        worksheet.column_dimensions[
            get_column_letter(index)
        ].width = width

    worksheet.freeze_panes = "A4"
    worksheet.auto_filter.ref = (
        f"A3:G{worksheet.max_row}"
    )

    # Return Excel file
    output = BytesIO()
    workbook.save(output)
    output.seek(0)

    response = HttpResponse(
        output.getvalue(),
        content_type=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
    )

    response["Content-Disposition"] = (
        'attachment; filename="promotion_report.xlsx"'
    )

    return response




@access_required(VIEW)
def promotion_report_pdf(request):
    from django.db.models import DecimalField

    today = timezone.localdate()

    qs = _visible_promotions(request.user)

    # Date filters
    date_from = parse_date(request.GET.get("from", ""))
    date_to = parse_date(request.GET.get("to", ""))

    if date_from:
        qs = qs.filter(
            sale_items__sale__created_at__date__gte=date_from
        )

    if date_to:
        qs = qs.filter(
            sale_items__sale__created_at__date__lte=date_to
        )

    # Store filter
    selected_store = request.GET.get("store")

    if selected_store:
        qs = qs.filter(
            Q(stores__isnull=True) |
            Q(stores__pk=selected_store)
        )

    # Status filter
    selected_status = request.GET.get("status")

    if selected_status == "active":
        qs = qs.filter(
            is_active=True,
            starts_on__lte=today,
            ends_on__gte=today,
        )
    elif selected_status == "scheduled":
        qs = qs.filter(is_active=True, starts_on__gt=today)
    elif selected_status == "expired":
        qs = qs.filter(is_active=True, ends_on__lt=today)
    elif selected_status == "inactive":
        qs = qs.filter(is_active=False)

    # Search
    qs = apply_search(
        qs,
        request.GET.get("q"),
        ["name", "description"],
    )

    qs = qs.annotate(
        transaction_count=Count(
            "sale_items__sale",
            distinct=True,
        ),
        products_sold=Count(
            "sale_items__variant__product",
            distinct=True,
        ),
        quantity_sold=Coalesce(
            Sum("sale_items__quantity"),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=3),
        ),
        returned_quantity=Coalesce(
            Sum("sale_items__returned_quantity"),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=3),
        ),
        discounts_granted=Coalesce(
            Sum("sale_items__promotion_discount_amount"),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=2),
        ),
        sales_generated=Coalesce(
            Sum(
                ExpressionWrapper(
                    F("sale_items__net_amount")
                    - F("sale_items__refunded_net"),
                    output_field=DecimalField(
                        max_digits=18,
                        decimal_places=2,
                    ),
                )
            ),
            Value(0),
            output_field=DecimalField(max_digits=18, decimal_places=2),
        ),
    ).order_by("name").distinct()

    # Create PDF
    output = BytesIO()

    doc = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=15 * mm,
        bottomMargin=18 * mm,
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Title"],
        fontSize=17,
        alignment=TA_CENTER,
        spaceAfter=5,
    )

    normal_style = ParagraphStyle(
        "ReportInfo",
        parent=styles["Normal"],
        fontSize=8,
        spaceAfter=4,
    )

    cell_style = ParagraphStyle(
        "ReportCell",
        parent=styles["Normal"],
        fontSize=7,
        leading=9,
    )

    header_style = ParagraphStyle(
        "ReportHeader",
        parent=cell_style,
        textColor=colors.white,
        fontName="Helvetica-Bold",
        alignment=TA_CENTER,
    )

    elements = []

    elements.append(
        Paragraph("PROMOTION REPORT", title_style)
    )

    elements.append(
        Paragraph(
            f"Generated: {timezone.localtime().strftime('%B %d, %Y %I:%M %p')}",
            normal_style,
        )
    )

    filter_description = []

    if date_from:
        filter_description.append(f"From: {date_from}")

    if date_to:
        filter_description.append(f"To: {date_to}")

    if selected_status:
        filter_description.append(
            f"Status: {selected_status.replace('_', ' ').title()}"
        )

    if selected_store:
        filter_description.append(f"Store ID: {escape(selected_store)}")

    if request.GET.get("q"):
        filter_description.append(
            f"Search: {escape(request.GET.get('q'))}"
        )

    if filter_description:
        elements.append(
            Paragraph(
                " | ".join(filter_description),
                normal_style,
            )
        )

    elements.append(Spacer(1, 8))

    # Table headers
    data = [[
        Paragraph("Promotion", header_style),
        Paragraph("Transactions", header_style),
        Paragraph("Products<br/>Sold", header_style),
        Paragraph("Quantity<br/>Sold", header_style),
        Paragraph("Returned<br/>Quantity", header_style),
        Paragraph("Discounts<br/>Granted", header_style),
        Paragraph("Sales<br/>Generated", header_style),
    ]]

    # Table data
    for promotion in qs:
        data.append([
            Paragraph(escape(promotion.name), cell_style),
            str(promotion.transaction_count),
            str(promotion.products_sold),
            f"{promotion.quantity_sold:,.3f}",
            f"{promotion.returned_quantity:,.3f}",
            f"₱{promotion.discounts_granted:,.2f}",
            f"₱{promotion.sales_generated:,.2f}",
        ])

    # Table formatting
    report_table = Table(
        data,
        colWidths=[
            55 * mm,
            25 * mm,
            25 * mm,
            27 * mm,
            27 * mm,
            35 * mm,
            35 * mm,
        ],
        repeatRows=1,
    )

    report_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#343A40")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#DEE2E6")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
                colors.white,
                colors.HexColor("#F5F6F7"),
            ]),
        ])
    )

    elements.append(report_table)

    # Page numbering
    def add_page_number(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.grey)

        canvas.drawRightString(
            landscape(A4)[0] - 12 * mm,
            9 * mm,
            f"Page {document.page}",
        )

        canvas.restoreState()

    doc.build(
        elements,
        onFirstPage=add_page_number,
        onLaterPages=add_page_number,
    )

    output.seek(0)

    response = HttpResponse(
        output.getvalue(),
        content_type="application/pdf",
    )

    response["Content-Disposition"] = (
        'attachment; filename="promotion_report.pdf"'
    )

    return response
