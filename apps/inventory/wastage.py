"""Single-lot losses reviewed through the stock adjustment queue."""
from datetime import datetime, time
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db.models import DecimalField, F, Q, Sum
from django.db.models.fields.json import KT
from django.db.models.functions import Cast
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.catalog.recipes import measures
from apps.core.store_inventory import report_allowed
from apps.core.utils import listing_pagination
from . import adjustment_review as review, services
from .lot_removal import RemovalForm
from .models import StockLevel, StockMovement, WasteReason
from .selectors import matching_stock

REASONS = {
    "trimming": "Trimming waste", "shrinkage": "Unexplained shrinkage", "breakage": "Breakage",
    "spill": "Spillage", "spoilage": "Spoilage", "expired": "Expired stock",
    "wrong_order": "Incorrectly prepared order", "packaging": "Damaged packaging",
    "preparation": "Preparation loss",
}


def reasons(branch_id):
    return {**REASONS, **{f"local_{pk}": label for pk, label in WasteReason.objects.filter(
        branch_id=branch_id).order_by("label").values_list("pk", "label")}}


def add_reason(request, workspace):
    if request.adjustment_access != "approve":
        raise PermissionDenied
    label = " ".join(request.POST.get("label", "").split())
    if not 1 <= len(label) <= 60 or label.casefold() in {v.casefold() for v in reasons(workspace.branch_id).values()}:
        messages.error(request, "Choose a new reason of up to 60 characters.")
    else:
        WasteReason.objects.get_or_create(branch_id=workspace.branch_id, label=label,
                                          defaults={"created_by": request.user})
    return redirect(review.history_url() + "&waste=1")


def levels(items, warehouses):
    return StockLevel.objects.filter(
        matching_stock(), variant__in=items, warehouse__in=warehouses,
    ).select_related("warehouse", "batch", "variant__product__base_unit", "variant__product__category")


def identity(level):
    batch = level.batch
    return dict(kind="waste", level=level.pk, warehouse=level.warehouse_id, variant=level.variant_id,
                batch=level.batch_id, number=batch.batch_number if batch else "",
                expiry=str(batch.expiry_date) if batch and batch.expiry_date else "",
                base=level.variant.product.base_unit_id)


class WasteForm(RemovalForm):
    measure = forms.ChoiceField(label="Unit", widget=forms.Select(attrs={"class": "form-select"}))
    reason = forms.ChoiceField(widget=forms.Select(attrs={"class": "form-select"}))

    def __init__(self, data, level, business):
        super().__init__(data)
        self.level = level
        product = level.variant.product
        self.units = {str(product.base_unit_id): (product.base_unit, Fraction(1))}
        self.units.update(measures([level.variant], business)[product.pk])
        self.fields["measure"].choices = [(key, unit.abbreviation) for key, (unit, _) in self.units.items()]
        expired = bool(level.batch and level.batch.expiry_date and level.batch.expiry_date < timezone.localdate())
        self.reasons = reasons(level.warehouse.store_id)
        choices = [(k, v) for k, v in self.reasons.items() if (k == "expired") == expired]
        self.fields["reason"].choices = choices if expired else [("", "Choose reason"), *choices]
        self.fields["note"].label = "What happened?"

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        level = self.level
        unit, ratio = self.units[data["measure"]]
        amount = data["quantity"]
        if not unit.allow_decimal and amount != amount.to_integral_value():
            raise forms.ValidationError(f"Enter whole {unit.abbreviation} or choose a smaller unit.")
        scaled = Fraction(amount) * 1000 / ratio
        if scaled.denominator != 1 or scaled > 99999999999999:
            raise forms.ValidationError("The stock quantity must convert exactly to three decimal places.")
        qty = Decimal(scaled.numerator) / 1000
        if level.lot_key != (level.batch_id or 0) or qty > level.quantity - level.quarantined - level.packed:
            raise forms.ValidationError("Insufficient loose stock. Check quarantined units and outstanding packages.")
        self.target = dict(identity(level), reason=data["reason"], label=self.reasons[data["reason"]],
                           measure=data["measure"], amount=str(amount), unit=unit.abbreviation)
        data.update(variant=level.variant, quantity=qty, batch_number="", expiry_date=None,
                    action="expired" if data["reason"] == "expired" else "damaged")
        return data


def request_page(request, workspace, header):
    warehouses = header.fields["warehouse"].queryset
    rows = levels(header.fields["variant"].queryset, warehouses)
    if "level" not in request.GET:
        if request.method != "GET":
            raise PermissionDenied
        q = request.GET.get("q", "").strip()[:100]
        rows = rows.annotate(available=F("quantity") - F("quarantined") - F("packed")).filter(available__gt=0)
        if q:
            rows = rows.filter(Q(variant__sku__icontains=q) | Q(variant__product__name__icontains=q) |
                               Q(batch__batch_number__icontains=q) | Q(warehouse__name__icontains=q))
        return render(request, "inventory/wastage.html", {
            **listing_pagination(request, rows.order_by("variant__product__name", "batch__expiry_date", "pk")),
            "q": q, "selecting": True,
        })
    pk = request.GET["level"]
    if not pk.isascii() or not pk.isdecimal() or len(pk) > 18:
        raise PermissionDenied
    level = get_object_or_404(rows, pk=pk)
    form = WasteForm(request.POST or None, level, workspace.business_id)
    token = signing.dumps([identity(level), uuid4().hex], salt="waste")
    if request.method == "POST":
        token = request.POST.get("token", "")
        try:
            original, key = signing.loads(token, salt="waste")
        except signing.BadSignature:
            raise PermissionDenied
        if (original != identity(level) or request.POST.get("warehouse") != str(level.warehouse_id)
                or request.POST.get("intent") != "submit" or "draft_version" in request.POST):
            raise PermissionDenied
        if form.is_valid():
            loss = level.variant.cost_price * form.cleaned_data["quantity"]
            form.target["category"] = level.variant.product.category.name
            form.target["loss"] = str(loss.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            try:
                doc = review.save(request, workspace, header, [form], key, True)
            except services.StockError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, f"{doc.reference} · Wastage submitted for review.")
                return redirect(review.history_url() + "&waste=1")
    return render(request, "inventory/wastage.html", {
        "form": form, "token": token, "workspace": workspace, "level": level,
        "available": level.quantity - level.quarantined - level.packed,
    })


def approve(location, items, doc, user):
    line, = doc.lines
    target = line["target"]
    level = levels(items, [location.pk]).select_for_update().filter(pk=target["level"]).first() if location else None
    if not level:
        raise services.StockError("The stock location or product is no longer available.")
    form = WasteForm(dict(quantity=target["amount"], measure=target["measure"], reason=target["reason"],
                          note=line["note"]), level, location.store.business_entity_id)
    if not form.is_valid():
        raise services.StockError("Check the lot balance, expiry and unit conversion before approving.")
    if "category" in target:
        form.target["category"] = target["category"]
    form.target["loss"] = target["loss"]
    if review.snapshot([form]) != doc.lines:
        raise services.StockError("Product or batch details changed. Submit a new wastage request.")
    qty = form.cleaned_data["quantity"]
    variant = level.variant
    expired = line["action"] == "expired"
    if not expired and services.reserved_quantity(variant, location) > max(
            0, services.sellable_on_hand(variant, location) - qty):
        raise services.StockError("This loss would use reserved stock. Review held sales first.")
    services.post_movement(
        warehouse=location, variant=variant, batch=level.batch, quantity=-qty, user=user,
        movement_type=StockMovement.Type.EXPIRED if expired else StockMovement.Type.DAMAGED,
        unit_cost=variant.cost_price, reference_type="stock_adjustment", reference_id=doc.key,
        reference_label=doc.reference, allow_negative=False,
        note=f"Wastage · {target['label']} · {line['note']}"[:255],
    )


class Period(forms.Form):
    start = forms.DateField(required=False, label="Submitted from",
                            widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}))
    end = forms.DateField(required=False, label="Through",
                          widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}))

    def clean(self):
        dates = super().clean()
        if dates.get("start") and dates.get("end") and dates["start"] > dates["end"]:
            raise forms.ValidationError("Choose an end date on or after the start date.")
        return dates


def monitor(request, rows, rights):
    rows = rows.filter(lines__0__target__kind="waste").order_by("-submitted_at", "-pk")
    period = Period(request.GET)
    if period.is_valid():
        if period.cleaned_data["start"]:
            start = datetime.combine(period.cleaned_data["start"], time.min)
            rows = rows.filter(submitted_at__gte=timezone.make_aware(start))
        if period.cleaned_data["end"]:
            end = datetime.combine(period.cleaned_data["end"], time.max)
            rows = rows.filter(submitted_at__lte=timezone.make_aware(end))
    else:
        rows = rows.none()
    reason = request.GET.get("reason")
    workspace = request.inventory_overview_workspace
    options = reasons(workspace.branch_id)
    if reason in options:
        rows = rows.filter(lines__0__target__reason=reason)
    groups = {"product": "lines__0__sku", "category": "lines__0__target__category",
              "location": "warehouse__name", "person": "creator__username", "reason": "lines__0__target__label"}
    group = request.GET.get("group", "product")
    if group not in groups:
        raise PermissionDenied
    key = groups[group]
    if key.startswith("lines__"):
        rows = rows.annotate(dimension=KT(key))
        key = "dimension"
    approved = rows.filter(status=review.State.APPROVED).order_by()
    from django.db.models import Count
    totals = {"events": Count("pk")}
    costs = report_allowed(request, "stock", "view_cost")
    total = None
    if costs:
        loss = Cast(KT("lines__0__target__loss"), DecimalField(max_digits=32, decimal_places=2))
        totals["amount"] = Sum(loss)
        total = rows.filter(status=review.State.APPROVED).aggregate(total=Sum(loss))["total"] or Decimal(0)
    grouped = approved.values(key).annotate(**totals).order_by("-amount" if costs else "-events", key)
    groups_data = [(r[key] or "Unclassified", r["events"], r.get("amount")) for r in grouped[:20]]
    rows = rows.defer("photo", "evidence")
    return render(request, "inventory/wastage.html", {
        **listing_pagination(request, rows), "rights": rights, "period": period, "costs": costs, "total": total,
        "workspace": workspace, "group": group, "groups_data": groups_data, "reasons": options, "statuses": [(k, v) for k, v in review.State.choices if k not in ("draft", "direct")],
        "q": request.GET.get("q", "")[:100],
    })
