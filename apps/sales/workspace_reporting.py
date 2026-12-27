"""Sales list controls and read-only stock checks for the selected branch."""
from collections import defaultdict
from datetime import date

from django.db.models import Sum
from django.urls import reverse

from apps.core import store_inventory, store_pos
from apps.core.tables import choice_filter
from apps.core.utils import day_start, next_day_start, parse_date
from apps.core.workspace_filters import selected_id
from apps.inventory.models import StockMovement
from apps.inventory.selectors import matching_stock


def local_dates(request, rows, field="created_at"):
    # Avoid MySQL CONVERT_TZ, which can return NULL without populated zone tables.
    options = {"date_filters": True}
    for key in ("from", "to"):
        raw = request.GET.get(key, "")
        options["date_" + key] = raw
        if not raw:
            continue
        day = parse_date(raw)
        if not day or day <= date.min or day >= date.max:
            rows = rows.none()
        elif key == "from":
            rows = rows.filter(**{field + "__gte": day_start(day)})
        else:
            rows = rows.filter(**{field + "__lt": next_day_start(day)})
    return rows, options


def related_filter(request, rows, filters, key, label, field, display="name", *, enabled=True):
    # Derive every option from the caller's already authorized rows.
    id_field = field + "_id"
    name = field + "__" + display
    choices = list(rows.exclude(**{id_field: None}).order_by(name, id_field)
                   .values_list(id_field, name).distinct()) if enabled else []
    selected = selected_id(request, key, choices)
    if choices:
        filters.append(choice_filter(request, key, label, choices))
    return rows.filter(**{id_field: selected}) if selected else rows


def receipt_link(request, scope, sale):
    if (sale.cashier_id == request.user.pk and store_pos.visible(request.user, scope)
            and store_pos.permitted(request.user, scope, (store_pos.OPEN, store_pos.CHECKOUT))
            and (not sale.customer_id or (
                sale.customer.business_entity_id == scope.business_id
                and "select_customer" in store_pos.options(request.user, scope)))):
        return reverse("sales:receipt", args=[sale.pk])
    return None


def stock_check(request, scope, sale, items, returned=None):
    warehouse = sale.warehouse
    if not warehouse.is_active or not store_inventory.visible(request.user, scope, "inventory:movement_list"):
        return None
    expected = defaultdict(int)
    for line in items:
        if returned:
            if line.restocked_base_quantity:
                expected[line.sale_item.variant_id] += line.restocked_base_quantity
        else:
            expected[line.variant_id] -= line.base_quantity
    document = returned or sale
    movements = StockMovement.objects.filter(
        matching_stock(), warehouse=warehouse, warehouse__store_id=scope.branch_id,
        warehouse__store__business_entity_id=scope.business_id,
        reference_type="sale_return" if returned else "sale", reference_id=str(document.pk),
        movement_type=StockMovement.Type.CUSTOMER_RETURN if returned else StockMovement.Type.POS_SALE,
    )
    actual = dict(movements.order_by().values("variant_id").annotate(
        total=Sum("quantity")).values_list("variant_id", "total"))
    complete = len(items) == document.items.count() and bool(items)
    return {"matched": complete and expected == actual, "restock_skipped": returned and not expected,
            "number": document.number, "location": warehouse.pk}
