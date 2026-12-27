"""Read-only filters and inventory checks for authorized purchasing pages."""
from collections import defaultdict
from datetime import date

from django.db.models import Sum

from apps.core import store_inventory
from apps.core.tables import choice_filter
from apps.core.utils import day_start, next_day_start, parse_date
from apps.core.workspace_filters import date_range, selected_id


def narrow(request, access, rows, field="order_date"):
    filters = []
    for key, label, choices, lookup in (
        ("supplier", "All suppliers", access.suppliers, "purchase_order__supplier_id"
         if field == "received_at" else "supplier_id"),
        ("location", "All locations", access.warehouses, "warehouse_id"),
    ):
        options = list(choices.order_by("name", "pk").values_list("pk", "name"))
        selected = selected_id(request, key, options)
        if selected:
            rows = rows.filter(**{lookup: selected})
        filters.append(choice_filter(request, key, label, options))

    if field == "order_date":
        rows, dates = date_range(request, rows, field)
    else:
        # Use local day boundaries without depending on MySQL timezone tables.
        dates = {"date_filters": True}
        for key in ("from", "to"):
            raw = request.GET.get(key, "")
            dates["date_" + key] = raw
            if raw:
                day = parse_date(raw)
                if not day or day == date.max:
                    rows = rows.none()
                elif key == "from":
                    rows = rows.filter(**{field + "__gte": day_start(day)})
                else:
                    rows = rows.filter(**{field + "__lt": next_day_start(day)})
    return rows, filters, dates


def posting_check(request, scope, document, items, *, receipt):
    from apps.inventory.models import StockMovement
    from apps.inventory.selectors import matching_stock

    if (not document.warehouse.is_active or document.warehouse.store_id != scope.branch_id
            or not store_inventory.visible(request.user, scope, "inventory:movement_list")):
        return None
    expected = defaultdict(int)
    for item in items:
        variant = item.po_item.variant_id if receipt else item.variant_id
        expected[variant] += item.base_quantity if receipt else -item.base_quantity
    movements = StockMovement.objects.filter(
        matching_stock(), warehouse_id=document.warehouse_id,
        warehouse__store__business_entity_id=scope.business_id,
        reference_type="receipt" if receipt else "purchase_return", reference_id=str(document.pk),
        movement_type=StockMovement.Type.PURCHASE_RECEIPT if receipt else StockMovement.Type.SUPPLIER_RETURN,
    )
    actual = dict(movements.order_by().values("variant_id").annotate(
        net=Sum("quantity")).values_list("variant_id", "net"))
    return {"matched": bool(expected) and expected == actual,
            "location": document.warehouse_id, "number": document.number}
