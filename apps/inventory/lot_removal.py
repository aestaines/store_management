"""Remove only the selected dated stock level, including after independent review."""
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.core import store_inventory
from . import adjustment_review, services
from .models import StockLevel, StockMovement
from .selectors import matching_stock


def access(user, workspace):
    if not workspace or not store_inventory.visible(user, workspace, "inventory:expiry"):
        return {}
    return {code: True for code in ("direct", "request")
            if store_inventory.adjustment_allowed(user, workspace, code)}


def identity(level):
    return dict(level=level.pk, variant=level.variant_id, warehouse=level.warehouse_id,
                batch=level.batch_id, number=level.batch.batch_number, expiry=level.batch.expiry_date.isoformat())


def levels():
    return StockLevel.objects.filter(
        matching_stock(), batch__expiry_date__isnull=False, warehouse__is_active=True,
    ).select_related("batch", "warehouse", "variant__product__base_unit")


def post(location, data, target, key, user):
    variant = data["variant"]
    level = levels().select_for_update().filter(pk=target["level"], warehouse=location, variant=variant).first()
    quarantined = "quarantine_version" in target
    if not level or identity(level) != {k: v for k, v in target.items() if k != "quarantine_version"} or level.lot_key != level.batch_id:
        raise services.StockError("This batch changed. Check expiration tracking and start a new adjustment.")
    expired = level.batch.expiry_date < timezone.localdate()
    if data["action"] != ("expired" if expired else "remove"):
        raise services.StockError("The expiry status changed. Start a new adjustment for this batch.")
    qty = data["quantity"]
    if quarantined and target["quarantine_version"] != level.quarantine_version:
        raise services.StockError("Quarantine changed. Review the batch and start a new request.")
    if qty > (level.quarantined if quarantined else level.quantity - level.quarantined - level.packed):
        raise services.StockError("The selected batch no longer has enough stock. Check its balance.")
    if not quarantined and not expired and services.reserved_quantity(variant, location) > max(
            0, services.sellable_on_hand(variant, location) - qty):
        raise services.StockError("This removal would use reserved stock. Review held sales first.")
    services.post_movement(
        warehouse=location, variant=variant, batch=level.batch, quantity=-qty, user=user,
        movement_type=StockMovement.Type.EXPIRED if expired else StockMovement.Type.ADJUSTMENT,
        unit_cost=variant.cost_price, reference_type="stock_adjustment", reference_id=key,
        reference_label=f"ADJ-{key[:10]}", allow_negative=False,
        from_quarantine=quarantined,
        note=(("Quarantine · " if quarantined else "") +
              ("Expired · " if expired else "Pull-out · ") + data["note"])[:255],
    )


class RemovalForm(forms.Form):
    quantity = forms.DecimalField(max_digits=14, decimal_places=3, min_value=services.Q3,
                                  widget=forms.NumberInput(attrs={"class": "form-control"}))
    note = forms.CharField(max_length=240, widget=forms.TextInput(attrs={"class": "form-control"}))

    def configure_quantity(self, unit):
        step = "0.001" if unit.allow_decimal else "1"
        self.fields["quantity"].widget.attrs.update(min=step, step=step)


def page(request, workspace, header):
    from .adjustments import Line
    requesting = request.GET.get("mode") == "request"
    rights = access(request.user, workspace)
    if ("request" if requesting else "direct") not in rights:
        raise PermissionDenied
    pk = request.GET["lot"]
    if not pk.isascii() or not pk.isdecimal() or len(pk) > 18 or len(request.GET.getlist("lot")) != 1:
        raise PermissionDenied
    items = header.fields["variant"].queryset
    level = get_object_or_404(levels(), pk=pk, warehouse__in=header.fields["warehouse"].queryset,
                              variant__in=items)
    if "quarantine" in request.GET:
        from .quarantine import page as manage
        return manage(request, workspace, level)
    if "source" in request.GET and request.GET.getlist("source") != ["quarantine"]:
        raise PermissionDenied
    quarantined = "source" in request.GET
    available = level.quarantined if quarantined else level.quantity - level.quarantined - level.packed
    today = timezone.localdate()
    days = (level.batch.expiry_date - today).days
    target = identity(level)
    if quarantined:
        target["quarantine_version"] = level.quarantine_version
    token = signing.dumps([target, days < 0, uuid4().hex], salt="lot-removal")
    form = RemovalForm(request.POST or None)
    form.configure_quantity(level.variant.product.base_unit)
    form.fields["quantity"].widget.attrs["max"] = available
    if request.method == "POST":
        token = request.POST.get("token", "")
        try:
            original, was_expired, key = signing.loads(token, salt="lot-removal")
        except signing.BadSignature:
            raise PermissionDenied
        if request.POST.get("warehouse") != str(level.warehouse_id) or "draft_version" in request.POST:
            raise PermissionDenied
        if requesting and request.POST.get("intent") != "submit":
            raise PermissionDenied
        if original != target or was_expired != (days < 0):
            form.add_error(None, "Batch details changed. Reopen the batch from expiration tracking.")
        elif form.is_valid():
            qty = form.cleaned_data["quantity"]
            line = Line(dict(variant=level.variant_id, action="expired" if days < 0 else "remove",
                             quantity=qty, note=form.cleaned_data["note"]), items=items)
            if qty > available:
                form.add_error("quantity", "Exceeds the quantity in this batch.")
            elif not line.is_valid():
                form.add_error("quantity", "Enter a whole number for this unit.")
            else:
                line.target = original
                try:
                    doc = adjustment_review.save(request, workspace, header, [line], key, requesting)
                except services.StockError as exc:
                    form.add_error(None, str(exc))
                else:
                    messages.success(request, f"{doc.reference} · {doc.get_status_display()}")
                    return redirect(adjustment_review.history_url())
    return render(request, "inventory/lot_removal.html", {
        "level": level, "days": days, "token": token, "form": form, "revision": workspace.revision,
        "quarantined": quarantined, "available": available, "requesting": requesting, "rights": rights,
    })
