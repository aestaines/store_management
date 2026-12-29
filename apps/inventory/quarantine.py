"""Isolate physical units without creating a stock movement or changing valuation."""
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.audit_logs import services as audit
from . import services as stock
from .lot_removal import RemovalForm, identity, levels

SALT = "batch-quarantine"


@transaction.atomic
def change(request, level, snapshot, qty, reason, action):
    stock._check_product(level.warehouse, level.variant, level.batch)
    locked = levels().select_for_update().filter(pk=level.pk).first()
    if not locked or [identity(locked), locked.quarantine_version] != snapshot:
        raise stock.StockError("The batch changed. Reopen the batch before making another change.")
    before = locked.quarantined
    if not locked.variant.product.base_unit.allow_decimal and qty != int(qty):
        raise stock.StockError("Enter a whole number for this unit.")
    expired = locked.batch.expiry_date < timezone.localdate()
    if action == "isolate":
        if qty > locked.quantity - before:
            raise stock.StockError("Quantity exceeds the units outside quarantine.")
        if not expired and qty > stock.available_for_sale(locked.variant, locked.warehouse):
            raise stock.StockError("Quarantining this amount would use stock reserved for held sales.")
        locked.quarantined += qty
        result = "Units quarantined. Physical stock is unchanged."
    elif action == "release":
        if expired:
            raise stock.StockError("Expired units cannot be released for sale. Use a write-off or supplier return.")
        if qty > before:
            raise stock.StockError("Quantity exceeds the quarantined balance.")
        locked.quarantined -= qty
        result = "Units released from quarantine."
    else:
        raise PermissionDenied
    locked.quarantine_version += 1
    locked.save(update_fields=["quarantined", "quarantine_version", "updated_at"])
    audit.record(audit.Action.INVENTORY, "inventory", user=request.user, request=request, instance=locked,
                 old={"quarantined": before}, new={"quarantined": locked.quarantined, "action": action,
                 "quantity": qty, "reason": reason, **identity(locked)},
                 message=f"{locked.variant.sku} · {locked.batch.batch_number} · {action} {qty} · {reason}")
    return result


def page(request, workspace, level):
    if request.GET.getlist("quarantine") != ["manage"] or request.GET.get("mode"):
        raise PermissionDenied
    form = RemovalForm(request.POST or None)
    form.fields["quantity"].widget.attrs["step"] = "0.001" if level.variant.product.base_unit.allow_decimal else "1"
    token = signing.dumps([identity(level), level.quarantine_version], salt=SALT)
    if request.method == "POST":
        try:
            snapshot = signing.loads(request.POST.get("token", ""), salt=SALT)
        except signing.BadSignature:
            raise PermissionDenied
        if snapshot[0]["level"] != level.pk or request.POST.get("warehouse") != str(level.warehouse_id):
            raise PermissionDenied
        if form.is_valid():
            try:
                result = change(request, level, snapshot, form.cleaned_data["quantity"],
                                form.cleaned_data["note"], request.POST.get("action"))
            except stock.StockError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, result)
                return redirect(reverse("inventory:expiry") + "?status=quarantine")
    return render(request, "inventory/quarantine.html", {
        "level": level, "free": level.quantity - level.quarantined, "revision": workspace.revision,
        "expired": level.batch.expiry_date < timezone.localdate(), "form": form, "token": token,
    })
