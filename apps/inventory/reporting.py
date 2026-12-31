"""Read-only reports built from the same filtered rows as the branch lists."""
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.urls import reverse

from apps.core import store_inventory
from apps.core.exporting import export_response
from .models import StockLevel, StockMovement
from .selectors import matching_stock


def downloads(request, resource):
    allowed = store_inventory.report_allowed(request, resource, "export")
    formats = request.GET.getlist("format")
    if formats and (not allowed or formats not in (["csv"], ["xlsx"]) or "detail" in request.GET):
        raise PermissionDenied
    if not allowed:
        return []
    query = request.GET.copy()
    query.pop("page", None)
    items = []
    for fmt, label in (("csv", "CSV"), ("xlsx", "Excel")):
        query["format"] = fmt
        items.append({"url": request.resolver_match.view_name, "label": label,
                      "icon": "fa-file-arrow-down", "query": "?" + query.urlencode()})
    return [{"label": "Export", "icon": "fa-download", "dropdown": items}]


def stock_file(fmt, variants, cost, show_packs=False):
    headers = ["SKU", "Product", "Category", "Unit", "In stock", "Reorder at", "Level"]
    if show_packs:
        headers.extend(["Unpacked", "In packages"])
    if cost:
        headers.append("Value (cost)")

    def rows():
        for v in variants.iterator(chunk_size=500):
            yield [v.sku, v.display_name, getattr(v.product.category, "name", ""),
                   v.product.base_unit.abbreviation, v.qty, v.product.reorder_level,
                   v.state] + ([v.unpacked, v.sealed] if show_packs else []) + ([v.value] if cost else [])

    return export_response(fmt, "stock-overview", headers, rows(), "Stock overview")


def movement_file(fmt, movements):
    headers = ["When", "Location", "SKU", "Product", "Batch", "Type", "Unit",
               "Change", "Balance", "Reference", "By", "Note"]
    rows = (
        [m.created_at, m.warehouse.name, m.variant.sku, m.variant.display_name,
         getattr(m.batch, "batch_number", ""), m.get_movement_type_display(),
         m.variant.product.base_unit.abbreviation, m.quantity, m.balance_after,
         m.reference_label, getattr(m.created_by, "username", ""), m.note]
        for m in movements.iterator(chunk_size=500)
    )
    return export_response(fmt, "stock-movements", headers, rows, "Stock movements")


def balances(request, variant, scope, can_review, can_adjust):
    fields = ("warehouse_id", "warehouse__name", "batch_id", "batch__batch_number")
    filters = {"warehouse__in": scope, "variant": variant}
    rows = {}
    levels = StockLevel.objects.filter(matching_stock(), **filters)
    for level in levels.values(*fields, "quantity"):
        rows[level["warehouse_id"], level["batch_id"]] = level

    if can_review:
        ledger = StockMovement.objects.filter(matching_stock(), **filters)
        for entry in ledger.order_by("created_at", "pk").values(
            *fields, "quantity", "balance_after",
        ).iterator(chunk_size=1000):
            key = entry["warehouse_id"], entry["batch_id"]
            row = rows.setdefault(key, {k: entry[k] for k in fields})
            row["net"] = row.get("net", 0) + entry["quantity"]
            row["last"] = entry["balance_after"]
            if row["net"] != row["last"]:
                row["gap"] = True
        for row in rows.values():
            if "last" not in row:
                row["status"] = "No history"
            elif "quantity" not in row:
                row["status"] = "Missing balance"
            elif row.get("gap") or row["quantity"] != row["last"]:
                row["status"] = "Review"
            else:
                row["status"] = "Matched"

    query = request.GET.copy()
    query.pop("detail", None)
    return render(request, "inventory/balances.html", {
        "title": "Stock balances", "variant": variant,
        "rows": sorted(rows.values(), key=lambda r: (r["warehouse__name"], r["batch__batch_number"] or "")),
        "can_review": can_review, "can_adjust": can_adjust,
        "back_url": reverse("inventory:overview") + "?" + query.urlencode(),
    })
