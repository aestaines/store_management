"""Branch adjustment worksheet. Use the existing single-line stock rules for each item."""
from uuid import UUID, uuid4

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Case, IntegerField, Q, Value, When
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from apps.core import store_inventory
from apps.core.inventory_overview_pilot import overview_visible
from apps.core.tables import format_qty
from . import adjustment_review, services
from .forms import AdjustmentLine
from .models import StockMovement
from .selectors import variant_stock_total


def info(item):
    product = item.product
    return dict(id=item.pk, sku=item.sku, name=item.display_name, unit=product.base_unit.abbreviation,
                fractional=product.base_unit.allow_decimal, batch=product.requires_batches,
                expiry=product.requires_expiry, stock=format_qty(item.balance) if hasattr(item, "balance") else "")


def lookup(request, items, workspace):
    q = request.GET.get("lookup", "").strip()[:100]
    if not q:
        return JsonResponse({"items": []})
    barcode = Q(pk__in=items.filter(barcodes__code=q, barcodes__business_key=workspace.business_id).values("pk"))
    matches = items.filter(Q(sku__icontains=q) | Q(product__name__icontains=q) | Q(name__icontains=q) | barcode)
    matches = matches.annotate(priority=Case(
        When(Q(sku__iexact=q) | barcode, then=Value(0)), default=Value(1), output_field=IntegerField()
    )).order_by("priority", "product__name", "sku")
    return JsonResponse({"items": [info(item) for item in matches[:20]]})


class Line(AdjustmentLine):
    def __init__(self, *args, items, **kwargs):
        super().__init__(*args, **kwargs)
        self.empty_permitted = False
        self.fields["variant"].queryset = items
        self.fields["variant"].widget = forms.HiddenInput()
        self.fields["action"].choices = [
            ("add", "Add stock"), ("remove", "Remove stock"), ("damaged", "Damaged"), ("expired", "Expired"),
        ]

    def clean(self):
        data = super().clean()
        if data.get("action") != "add":
            data["batch_number"], data["expiry_date"] = "", None
        elif item := data.get("variant"):
            if not item.product.requires_batches:
                data["batch_number"] = ""
            if not item.product.requires_expiry:
                data["expiry_date"] = None
        return data


Lines = forms.formset_factory(Line, extra=0, min_num=0, max_num=100, validate_max=True, absolute_max=100)


@transaction.atomic
def post(request, location, lines, key):
    if StockMovement.objects.filter(reference_type="stock_adjustment", reference_id=key).exists():
        raise services.StockError("This adjustment was already posted. Open a new form.")
    for index, line in enumerate(lines, 1):
        data = line.cleaned_data
        reason, quantity = line.movement_type_and_sign()
        try:
            if getattr(line, "target", None):
                from . import lot_removal
                lot_removal.post(location, data, line.target, key, request.user)
                continue
            services.adjust_stock(
                warehouse=location, variant=data["variant"], quantity=quantity, reason=reason, user=request.user,
                batch_number=data["batch_number"] or f"ADJ-{key}-{index}", expiry_date=data["expiry_date"],
                note=data["note"], request=request, adjustment_key=key,
            )
        except services.StockError as exc:
            raise services.StockError(f"Row {index} · {data['variant'].sku} — {exc}") from exc


def worksheet(request, workspace, header):
    data = request.POST.copy() if request.method == "POST" else None
    requesting = request.GET.get("mode") == "request"
    draft_version = request.POST.get("draft_version", "")
    draft = None
    if requesting and data is None and "draft" in request.GET and "lookup" not in request.GET:
        draft = get_object_or_404(adjustment_review.branch_records(workspace), creator=request.user,
                                  status="draft", key=request.GET["draft"])
        header.initial["warehouse"] = draft.warehouse_id
        draft_version = draft.updated_at.isoformat()
    warehouses = header.fields["warehouse"].queryset
    if data is None and not header.initial.get("warehouse"):
        if request.GET.get("warehouse"):
            header.initial["warehouse"] = request.GET["warehouse"]
        else:
            first = warehouses.order_by("-is_default", "pk").first()
            if first:
                header.initial["warehouse"] = first.pk
    warehouse = header["warehouse"].value()
    if data is not None and not warehouse:
        raise PermissionDenied
    if warehouse and (not str(warehouse).isascii() or not str(warehouse).isdecimal() or len(str(warehouse)) > 18
                      or not warehouses.filter(pk=warehouse).exists()):
        raise PermissionDenied
    items = header.fields["variant"].queryset.select_related("product__base_unit", "product__category")
    show_stock = overview_visible(request.user, workspace)
    if show_stock:
        items = items.annotate(balance=variant_stock_total(warehouses=warehouses.filter(pk=warehouse)))
    if data is None and "lookup" in request.GET:
        return lookup(request, items, workspace)
    initial = None
    key = uuid4().hex
    if data is not None:
        try:
            key = UUID(data.get("adjustment_key", "")).hex
            total = int(data.get("rows-TOTAL_FORMS", ""))
        except ValueError:
            raise PermissionDenied
        if not 0 <= total <= 100 or data.get("rows-INITIAL_FORMS") != "0":
            raise PermissionDenied
    elif draft:
        key = draft.key
        data = adjustment_review.form_data(draft)
    elif header.initial.get("variant"):
        initial = info(items.get(pk=header.initial["variant"]))
    rows = Lines(data, prefix="rows", form_kwargs={"items": items})
    error = ""
    if data is not None and rows.is_valid() and not draft:
        if not rows.forms:
            error = "Add at least one product."
        else:
            try:
                doc = adjustment_review.save(request, workspace, header, rows, key, requesting)
            except services.StockError as exc:
                error = str(exc)
            else:
                if requesting:
                    messages.success(request, "Draft saved." if doc.status == "draft" else "Adjustment submitted for approval.")
                    return redirect(adjustment_review.history_url())
                messages.success(request, f"Adjustments posted. Reference ADJ-{key[:10]}.")
                if store_inventory.visible(request.user, workspace, "inventory:movement_list"):
                    return redirect("inventory:movement_list")
                return redirect("stores:store_management")
    for row in rows:
        item = row.cleaned_data.get("variant")
        row.item = info(item) if item else None
    return render(request, "inventory/adjustments.html", dict(
        requesting=requesting, draft_version=draft_version,
        can_request=store_inventory.adjustment_allowed(request.user, workspace, "request"),
        header=header, rows=rows, initial=initial, show_stock=show_stock, revision=workspace.revision, key=key, error=error))
