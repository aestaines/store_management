from django.db import transaction
from django.contrib import messages
from django.utils import timezone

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
