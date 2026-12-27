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

from django.core.exceptions import PermissionDenied

from apps.core.crud import (
    apply_search,
    delete_with_audit,
    model_form_view,
    render_list,
)
from apps.core import store_promotions
from .scope import PromotionScope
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


def _allowed(request, name):
    scope = getattr(request, "promotion_scope", None)
    if scope:
        return store_promotions.visible(request.user, scope, "promotions:" + name)
    return name.startswith("report") or request.user.has_perm(MANAGE)


def _actions(request):
    actions = _edit_actions()
    if not hasattr(request, "promotion_scope"):
        return actions
    result = []
    for item in actions:
        name = item["url"].split(":")[1]
        if name != "detail" and not _allowed(request, name):
            continue
        item.pop("perm", None)
        if item.get("post"):
            item["workspace_revision"] = request.promotion_scope.revision
        if name in ("edit", "delete"):
            item["when"] = "can_manage_inactive"
        result.append(item)
    return result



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


@store_promotions.access(VIEW)
def promotion_list(request):
    manageable = _scope(request).manageable().filter(
        pk=OuterRef("pk")
    )

    manageable_active = manageable.filter(is_active=True)
    manageable_inactive = manageable.filter(is_active=False)

    qs = _scope(request).visible().annotate(
        product_count=Count("products", distinct=True),
        store_count=Count("stores", distinct=True),
        can_manage=Exists(manageable),
        can_manage_active=Exists(manageable_active),
        can_manage_inactive=Exists(manageable_inactive),
    )

    qs = apply_search(qs, request.GET.get("q"), ["name", "description"])

    status = request.GET.get("status")

    today = timezone.localdate()
    if status == "active":
        qs = qs.filter(is_active=True)
        if hasattr(request, "promotion_scope"):
            qs = qs.filter(starts_on__lte=today, ends_on__gte=today)
    elif status == "scheduled":
        qs = qs.filter(is_active=True, starts_on__gt=today)
    elif status == "expired":
        qs = qs.filter(is_active=True, ends_on__lt=today)
    elif status == "inactive":
        qs = qs.filter(is_active=False)

    kind = request.GET.get("discount_type")
    if kind:
        qs = qs.filter(discount_type=kind)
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
        ] if _allowed(request, "report") else [],
        search_placeholder="Search promotions",
        create_url=reverse("promotions:create") if _allowed(request, "create") else None,
        create_label="Create promotion",
        filters=[
            choice_filter(
                request,
                "status",
                "Any status",
                [
                    ("active", "Active"),
                    ("scheduled", "Scheduled"),
                    ("expired", "Expired"),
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
            choice_filter(request, "discount_type", "All discounts", Promotion.DiscountType.choices),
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
        actions=_actions(request),
        empty_text="No promotions found. Create your first promotion.",
        
    )

@store_promotions.access(MANAGE)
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
        subtitle=("Save an inactive promotion, then activate it from the list." if hasattr(request, "promotion_scope")
                  else "Leave stores empty to create a promotion available in all stores of this business."),
        user=request.user, workspace_request=request,
    )
    

@store_promotions.access(VIEW)
def promotion_detail(request, pk):
    promotion = get_object_or_404(
        _scope(request).visible().prefetch_related(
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
            "covered_stores": promotion.stores.all() if not hasattr(request, "promotion_scope")
                              else promotion.stores.filter(pk__in=_scope(request).stores),
            "can_manage": _allowed(request, "edit") and _scope(request).manageable().filter(pk=pk).exists()
                          and not (hasattr(request, "promotion_scope") and promotion.is_active),
        },
    )


@store_promotions.access(MANAGE)
def promotion_edit(request, pk):
    promotion = get_object_or_404(
        _scope(request).manageable(),
        pk=pk,
    )

    if hasattr(request, "promotion_scope") and promotion.is_active:
        raise PermissionDenied("Deactivate this promotion before editing.")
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
        user=request.user, workspace_request=request,
    )


@store_promotions.access(MANAGE)
@require_POST
def promotion_delete(request, pk):
    promotion = get_object_or_404(
        _scope(request).manageable(),
        pk=pk,
    )

    if hasattr(request, "promotion_scope") and (promotion.is_active or promotion.sale_items.exists()):
        raise PermissionDenied("Only unused inactive promotions can be deleted.")
    delete_with_audit(
        request,
        promotion,
        module="promotions",
        label="Promotion",
        fields=PROMOTION_FIELDS,
    )

    return redirect("promotions:list")

def _scope(request):
    if not hasattr(request, "_promotion_scope"):
        request._promotion_scope = PromotionScope(request.user, request)
    return request._promotion_scope


@store_promotions.access(MANAGE)
@require_POST
def promotion_toggle_status(request, pk):
    promotion = get_object_or_404(
        _scope(request).manageable(),
        pk=pk,
    )

    if hasattr(request, "promotion_scope") and not promotion.is_active:
        from apps.catalog.business_scope import business_products
        products = promotion.products.all()
        stores = promotion.stores.all()
        if (not products.exists() or products.exclude(pk__in=business_products(
                promotion.business_entity_id).filter(is_active=True)).exists()
                or stores.filter(is_active=False).exists()):
            messages.error(request, "Review inactive or unavailable products and branches before activation.")
            return redirect("promotions:list")
        conflicts = _scope(request).visible().filter(
            is_active=True, products__in=products, starts_on__lte=promotion.ends_on,
            ends_on__gte=promotion.starts_on,
        ).exclude(pk=pk)
        if stores.exists():
            conflicts = conflicts.filter(Q(stores__isnull=True) | Q(stores__in=stores))
        if conflicts.exists():
            messages.error(request, "Another active promotion covers these products, dates and branches.")
            return redirect("promotions:list")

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



def _spreadsheet_text(name):
    return "'" + name if name.lstrip().startswith(("=", "+", "-", "@")) else name


def _report_rows(request):
    scope = _scope(request)
    today = timezone.localdate()
    try:
        date_from = parse_date(request.GET.get("from", ""))
        date_to = parse_date(request.GET.get("to", ""))
    except ValueError:
        raise PermissionDenied("Invalid promotion report dates.")
    if ((request.GET.get("from") and not date_from) or (request.GET.get("to") and not date_to)
            or (date_from and date_to and date_to < date_from)):
        raise PermissionDenied("Invalid promotion report dates.")
    selected_store = request.GET.get("store")
    stores = scope.stores
    qs = scope.visible()
    if selected_store:
        if not (selected_store.isascii() and selected_store.isdecimal() and len(selected_store) <= 19 and int(selected_store) < 2**63
                and stores.filter(pk=selected_store).exists()):
            raise PermissionDenied
        stores = stores.filter(pk=selected_store)
        qs = qs.filter(Q(stores__isnull=True) | Q(stores__pk=selected_store))

    sales = Q(
        sale_items__sale__store__in=stores,
        sale_items__sale__warehouse__store_id=F("sale_items__sale__store_id"),
        sale_items__variant__product__business_entity_id=scope.business_id,
    )
    if date_from:
        sales &= Q(sale_items__sale__created_at__date__gte=date_from)
    if date_to:
        sales &= Q(sale_items__sale__created_at__date__lte=date_to)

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

    # Keep store coverage joins out of the aggregation to count each line once.
    rows = Promotion.objects.filter(pk__in=qs.values("pk")).annotate(
        transaction_count=Count(
            "sale_items__sale",
            distinct=True, filter=sales,
        ),
        products_sold=Count(
            "sale_items__variant__product",
            distinct=True, filter=sales,
        ),
        quantity_sold=Coalesce(
            Sum("sale_items__quantity", filter=sales),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=3),
        ),
        returned_quantity=Coalesce(
            Sum("sale_items__returned_quantity", filter=sales),
            Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=3),
        ),
        discounts_granted=Coalesce(
            Sum("sale_items__promotion_discount_amount", filter=sales),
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
                ), filter=sales,
            ),
            Value(0),
            output_field=DecimalField(max_digits=18, decimal_places=2),
        ),
    )
    if date_from or date_to:
        rows = rows.filter(transaction_count__gt=0)
    return rows.order_by("name", "pk")


@store_promotions.access(VIEW)
def promotion_report(request):
    today = timezone.localdate()
    qs = _report_rows(request)
    stores = _scope(request).stores

    store_choices = [
        (str(store.pk), store.name)
        for store in stores
    ]

    # Summary
    visible = qs if hasattr(request, "promotion_scope") else _scope(request).visible()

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
                            "query": "?" + request.GET.urlencode(),
                            "icon": "fa-file-csv",
                        },
                        {
                            "label": "Export Excel",
                            "url": "promotions:report_excel",
                            "query": "?" + request.GET.urlencode(),
                            "icon": "fa-file-excel",
                        },
                        {
                            "label": "Export PDF",
                            "url": "promotions:report_pdf",
                            "query": "?" + request.GET.urlencode(),
                            "icon": "fa-file-pdf",
                        },
                    ],
                    "query": f"?{request.GET.urlencode()}" if request.GET else "",
                },
        ] if _allowed(request, "report_csv") else [],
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
                "Current branch" if hasattr(request, "promotion_scope") else "All stores",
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




@store_promotions.access(VIEW)
def promotion_report_csv(request):
    qs = _report_rows(request)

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
            _spreadsheet_text(promotion.name),
            promotion.transaction_count,
            promotion.products_sold,
            promotion.quantity_sold,
            promotion.returned_quantity,
            promotion.discounts_granted,
            promotion.sales_generated,
        ])

    return response



@store_promotions.access(VIEW)
def promotion_report_excel(request):
    qs = _report_rows(request)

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
            _spreadsheet_text(promotion.name),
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




@store_promotions.access(VIEW)
def promotion_report_pdf(request):
    qs = _report_rows(request)
    date_from = parse_date(request.GET.get("from", ""))
    date_to = parse_date(request.GET.get("to", ""))
    selected_status = request.GET.get("status")
    selected_store = request.GET.get("store")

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
