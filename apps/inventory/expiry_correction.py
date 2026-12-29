"""Reclassify physically verified stock without rewriting a shared batch."""
from decimal import Decimal
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.accounts.tenant_access import tenant_warehouses
from apps.audit_logs import services as audit
from apps.catalog.business_scope import business_variants
from apps.catalog.models import ProductVariant
from apps.core import store_inventory
from apps.core.forms import BootstrapFormMixin
from apps.core.utils import listing_pagination
from . import services as stock
from .models import Batch, StockCount, StockLevel, StockMovement
from .selectors import matching_stock


class CorrectionForm(BootstrapFormMixin, forms.Form):
    quantity = forms.DecimalField(label="Verified quantity", min_value=Decimal("0.001"),
                                  max_digits=14, decimal_places=3)
    batch = forms.CharField(label="Destination lot", required=False, max_length=60,
                            help_text="Use the printed lot number or leave blank for a new internal lot.")
    expiry = forms.DateField(label="Printed expiry date", widget=forms.DateInput(attrs={"type": "date"}))
    reason = forms.CharField(label="Reason or count reference", max_length=200)


def available(request, workspace):
    return store_inventory.visible(request.user, workspace, "inventory:expiry") and store_inventory.visible(
        request.user, workspace, "inventory:adjust")


def pending(request, workspace):
    locations = tenant_warehouses(request.user, workspace_business=workspace.business_id).filter(
        store_id=workspace.branch_id, is_active=True)
    variants = business_variants(ProductVariant.objects.all(), workspace.business_id).filter(
        Q(product__track_expiry=True) | Q(product__category__require_expiry=True,
                                           product__category__business_entity_id=workspace.business_id))
    return StockLevel.objects.filter(
        matching_stock(), warehouse__in=locations, variant__in=variants, quantity__gt=0,
        batch__expiry_date__isnull=True,
    ).select_related("warehouse", "variant__product__base_unit", "batch")


def version(row):
    return signing.Signer(salt="inventory.expiry.correction").signature(
        f"{row.pk}:{row.variant_id}:{row.warehouse_id}:{row.batch_id}:{row.quantity}:{row.updated_at.isoformat()}")


@transaction.atomic
def correct(request, rows, pk, data):
    row = rows.select_for_update().filter(pk=pk).first()
    if not row or version(row) != request.POST.get("version"):
        raise stock.StockError("Stock changed. Reopen the item and verify the remaining quantity.")
    item, location = row.variant, row.warehouse
    qty, expiry = data["quantity"], data["expiry"]
    if qty > row.quantity or (not item.product.base_unit.allow_decimal and qty % 1):
        raise stock.StockError("Check the remaining quantity and the unit’s allowed precision.")
    if StockCount.objects.filter(warehouse=location, status__in=(StockCount.Status.OPEN, StockCount.Status.PENDING)).exists():
        raise stock.StockError("Finish the open count at this location before correcting lots.")
    if expiry < timezone.localdate() and stock.reserved_quantity(item, location) > 0:
        raise stock.StockError("Resolve reservations for this item before marking stock expired.")

    reference = uuid4().hex
    number = data["batch"] or "EXP-" + reference[:16].upper()
    lot, created = Batch.objects.select_for_update().get_or_create(
        variant=item, batch_number=number, defaults={"expiry_date": expiry})
    if not created and lot.expiry_date != expiry:
        raise stock.StockError("This lot has a different or missing date. Use another lot or leave it blank.")
    common = dict(warehouse=location, variant=item, movement_type=StockMovement.Type.ADJUSTMENT,
                  user=request.user, unit_cost=item.cost_price, reference_type="expiry_correction",
                  reference_id=reference, reference_label="Expiry correction " + reference[:10],
                  note=data["reason"], allow_negative=False)
    debit = stock.post_movement(batch=row.batch, quantity=-qty, **common)
    credit = stock.post_movement(batch=lot, quantity=qty, **common)
    audit.record(audit.Action.INVENTORY, "inventory", request=request, instance=item,
                 old={"level": row.pk, "batch": row.batch_id, "quantity": str(row.quantity)},
                 new={"warehouse": location.pk, "batch": lot.pk, "lot": number, "expiry": expiry.isoformat(),
                      "moved": str(qty), "remaining": str(debit.balance_after), "reason": data["reason"],
                      "movements": [debit.pk, credit.pk], "reference": reference},
                 message=f"Expiry correction for {item.sku} at {location}: {qty} to {number}, expires {expiry}.")
    return number


def page(request, workspace):
    if not workspace or not available(request, workspace):
        raise PermissionDenied
    rows = pending(request, workspace)
    url = reverse("inventory:adjust") + "?mode=expiry"
    q = request.GET.get("q", "").strip()[:100]
    context = {"url": url, "revision": workspace.revision, "branch": workspace.branch_id, "q": q}
    if "level" in request.GET:
        raw = request.GET["level"]
        if not raw.isascii() or not raw.isdigit() or len(raw) > 18:
            raise PermissionDenied
        row = rows.filter(pk=int(raw)).first()
        if not row:
            messages.warning(request, "This stock is no longer available for correction.")
            return redirect(url)
        form = CorrectionForm(request.POST if request.method == "POST" else None)
        if request.method == "POST" and form.is_valid():
            try:
                lot = correct(request, rows, row.pk, form.cleaned_data)
            except stock.StockError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, f"Expiry recorded for {row.variant.sku} in lot {lot}.")
                return redirect(url)
        context.update(row=row, form=form, version=request.POST.get("version", version(row)))
    else:
        if request.method == "POST":
            raise PermissionDenied
        if q:
            rows = rows.filter(Q(variant__sku__icontains=q) | Q(variant__product__name__icontains=q)
                               | Q(warehouse__name__icontains=q) | Q(batch__batch_number__icontains=q))
        context["can_review"] = store_inventory.visible(request.user, workspace, "inventory:movement_list")
        context.update(listing_pagination(request, rows.order_by("variant__product__name", "pk")))
    return render(request, "inventory/expiry_correction.html", context)
