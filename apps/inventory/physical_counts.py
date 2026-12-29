"""Physical counts in the selected branch. The view locks the count before each write."""
import json
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.catalog.models import ProductBarcode
from apps.core import store_inventory
from . import services
from .models import StockCount, StockCountItem, StockLevel, StockMovement

State = StockCount.Status
StockError = services.StockError


def entry_fields(data, items):
    fields = {key: value for key, value in data.items() if key.startswith("counted_")}
    if "entries" in data:
        if not data["entries"]:
            raise StockError("No quantities were sent. Enable JavaScript and reload the count sheet.")
        if fields:
            raise PermissionDenied
        try:
            fields = json.loads(data["entries"])
        except (ValueError, RecursionError):
            raise PermissionDenied
    if not isinstance(fields, dict) or set(fields) != {f"counted_{item.pk}" for item in items}:
        raise PermissionDenied
    if any(not isinstance(value, str) or len(value) > 32 for value in fields.values()):
        raise PermissionDenied
    return fields


def quantities(data, items):
    fields = entry_fields(data, items)
    field = forms.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal(0), required=False)
    errors = []
    for item in items:
        raw = fields[f"counted_{item.pk}"]
        try:
            value = field.clean(raw.strip())
        except forms.ValidationError:
            errors.append(f"{item.variant.sku} needs a nonnegative quantity with up to three decimal places.")
            item.counted_quantity = None
            continue
        if value is not None and not item.variant.product.base_unit.allow_decimal and value != int(value):
            errors.append(f"Enter a whole number for {item.variant.sku}.")
        item.counted_quantity = value
    if errors:
        raise StockError(errors[0])


def balances(count, lock=False):
    levels = StockLevel.objects.filter(warehouse=count.warehouse,
                                       variant_id__in=count.items.order_by().values("variant_id")).order_by("pk")
    if lock:
        levels = levels.select_for_update()
    return {(v, lot): qty for v, lot, qty in levels.values_list("variant_id", "batch_id", "quantity")}


def independent(count, actor):
    return actor.pk != count.submitted_by_id and not count.counters.filter(pk=actor.pk).exists()


def review(count, items, actor, action, note):
    if not independent(count, actor):
        raise PermissionDenied
    if len(note) > 500 or (action == "return" and not note):
        raise StockError("Give a reason for a recount. Review notes can contain up to 500 characters.")
    current = balances(count, lock=True)
    count.reviewed_by = actor
    count.review_note = note
    if action == "return":
        for item in items:
            item.expected_quantity = current.get((item.variant_id, item.batch_id), 0)
            item.counted_quantity = None
        StockCountItem.objects.bulk_update(items, ["expected_quantity", "counted_quantity"], batch_size=300)
        count.status = State.OPEN
        count.submitted_at = count.submitted_by = None
        return "Returned for a fresh count. No stock was changed."
    if not items or any(item.counted_quantity is None for item in items):
        raise StockError("Return this incomplete sheet for a recount.")
    for item in items:
        if current.get((item.variant_id, item.batch_id), 0) != item.expected_quantity:
            raise StockError(f"Stock changed for {item.variant.sku}. Return the sheet for a recount.")
    adjusted = 0
    for item in items:
        if item.difference:
            services.post_movement(
                warehouse=count.warehouse, variant=item.variant, batch=item.batch, quantity=item.difference,
                movement_type=StockMovement.Type.ADJUSTMENT, user=actor, unit_cost=item.variant.cost_price,
                reference_type="count", reference_id=count.pk, reference_label=count.number,
                note=f"Stock count {count.number}",
            )
            adjusted += 1
    count.status = State.APPLIED
    count.applied_at = timezone.now()
    return f"Count approved. {adjusted} stock lines adjusted."


@transaction.atomic
def change(request, count, items):
    data = request.POST
    action = data["action"]
    if data.get("version") != str(count.version):
        raise StockError("This sheet changed. Reload and check the latest entries.")
    if count.status not in (State.OPEN, State.PENDING):
        raise StockError("This count is closed.")
    if action not in ("save", "submit") and any(k == "entries" or k.startswith("counted_") for k in data):
        raise PermissionDenied
    if action != "cancel" and not count.warehouse.is_active:
        raise StockError("This warehouse is inactive.")
    previous = count.status
    before = {"status": previous}
    if action == "return":
        before["lines"] = [{"variant": row.variant_id, "batch": row.batch_id, "expected": row.expected_quantity,
                            "counted": row.counted_quantity} for row in items]
    if action == "cancel":
        count.status = State.CANCELLED
        message = "Count cancelled. No stock was changed."
    elif previous == State.OPEN and action in ("save", "submit"):
        quantities(data, items)
        if not items:
            raise StockError("This sheet is empty. Cancel it and check the warehouse or category.")
        if action == "submit" and any(item.counted_quantity is None for item in items):
            raise StockError("Complete every line before submitting. Enter zero for missing stock.")
        StockCountItem.objects.bulk_update(items, ["counted_quantity"], batch_size=300)
        count.counters.add(request.user)
        message = "Counted quantities saved."
        if action == "submit":
            count.status = State.PENDING
            count.submitted_by = request.user
            count.submitted_at = timezone.now()
            message = "Count submitted for independent review. No stock was changed."
    elif previous == State.PENDING and action in ("approve", "return"):
        message = review(count, items, request.user, action, data.get("remarks", "").strip())
    else:
        raise PermissionDenied
    count.version += 1
    count.requires_review = True
    count.save()
    audit.record(audit.Action.INVENTORY, "inventory", request=request, instance=count,
                 old=before, new={"status": count.status, "action": action, "version": count.version,
                 "note": count.review_note if action in ("approve", "return") else ""},
                 message=f"{count.number} · {message}")
    return message


def detail(request, workspace, count):
    lines = count.items.select_related("variant__product__base_unit", "batch")
    items = list(lines.select_for_update() if request.method == "POST" else lines)
    if request.method == "GET" and request.GET.get("sheet") == "1":
        return render(request, "inventory/count_sheet.html", {"items": items, "count": count})
    error = ""
    if request.method == "POST":
        try:
            message = change(request, count, items)
        except StockError as exc:
            if request.POST["action"] not in ("save", "submit") or request.POST.get("version") != str(count.version):
                messages.error(request, str(exc))
                return redirect("inventory:count_detail", pk=count.pk)
            error = str(exc)
        else:
            messages.success(request, message)
            return redirect("inventory:count_detail", pk=count.pk)

    def allowed(action):
        return store_inventory.visible(request.user, workspace, "inventory:count_detail", count_action=action)

    editing = count.status == State.OPEN and allowed("save")
    reviewing = count.status == State.PENDING and allowed("approve") and independent(count, request.user)
    show_expected = not count.blind or reviewing or count.status == State.APPLIED
    barcodes = {}
    if editing:
        for variant, code in ProductBarcode.objects.filter(
            business_key=workspace.business_id, variant_id__in=lines.order_by().values("variant_id"),
        ).values_list("variant_id", "code"):
            barcodes.setdefault(str(variant), []).append(code)
    current = balances(count) if reviewing else {}
    for item in items:
        item.changed = reviewing and current.get((item.variant_id, item.batch_id), 0) != item.expected_quantity
    return render(request, "inventory/physical_count.html", {
        "count": count, "items": items, "revision": workspace.revision, "error": error, "barcodes": barcodes,
        "editing": editing, "reviewing": reviewing, "show_expected": show_expected,
        "can_cancel": count.status in (State.OPEN, State.PENDING) and allowed("cancel"),
        "changed": any(i.changed for i in items), "variances": sum(bool(i.difference) for i in items),
        "completed": sum(i.counted_quantity is not None for i in items),
    })
