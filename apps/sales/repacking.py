"""Atomic bulk and shelf-package repacking using the existing reservation ledger."""
import hashlib
import json
import re
from decimal import Decimal
from uuid import UUID, uuid4

from django import forms
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.catalog.models import Product
from apps.inventory import services as stock
from . import weighing
from .models import PackageRepack, WeighedPackage

MAX_ROWS = 8


class OutputForm(forms.Form):
    gross = forms.DecimalField(max_digits=8, decimal_places=3, min_value=Decimal("0.001"))
    tare = forms.IntegerField(min_value=0, max_value=99999999, required=False)
    count = forms.IntegerField(min_value=1, max_value=200)
    cost = forms.DecimalField(max_digits=10, decimal_places=2, min_value=0, required=False)

    def clean(self):
        data = super().clean()
        if "gross" in data and data["gross"] * 1000 <= (data.get("tare") or 0):
            raise forms.ValidationError("Gross weight must exceed tare.")
        return data


def outputs_from(post):
    rows = []
    for i in range(1, MAX_ROWS + 1):
        raw = {k: post.get(f"{k}_{i}", "").strip() for k in ("gross", "tare", "count", "cost")}
        if not any(raw[k] for k in raw):
            continue
        form = OutputForm(raw)
        if not form.is_valid():
            raise ValueError(f"Output {i}: " + "; ".join(str(e) for errors in form.errors.values() for e in errors))
        d = form.cleaned_data
        rows.append(dict(gross=format(d["gross"], ".3f"), tare=str(d.get("tare") or 0),
                         count=str(d["count"]), cost=format(d.get("cost") or 0, ".2f")))
    if not rows or sum(int(x["count"]) for x in rows) > 200:
        raise ValueError("Enter at least one output and no more than 200 packages per transaction.")
    return rows


@transaction.atomic
def repack(*, warehouse, variant, user, key, rows, reason, rate, level_id="", source_code="", expiry=""):
    """One transaction, one source lot, many output sizes; no stock mutation on failure."""
    if not reason.strip() or len(reason) > 255 or not rows or len(rows) > MAX_ROWS:
        raise ValueError("Enter a reason and up to eight package sizes.")
    if any(not re.fullmatch(r"[1-9][0-9]{0,2}", row.get("count", "")) for row in rows):
        raise ValueError("Enter positive package counts.")
    if sum(int(row["count"]) for row in rows) > 200:
        raise ValueError("A run can create up to 200 packages.")
    key = UUID(str(key))
    Product.objects.select_for_update().get(pk=variant.product_id)
    variant = weighing.catalogue(warehouse).select_for_update().get(pk=variant.pk)
    digest = hashlib.sha256(json.dumps([rows, reason, rate, level_id, source_code, expiry],
                                      sort_keys=True).encode()).hexdigest()
    existing = PackageRepack.objects.filter(pk=key).first()
    if existing:
        if (existing.warehouse_id, existing.variant_id, existing.operator_id, existing.digest) != (
                warehouse.pk, variant.pk, user.pk, digest):
            raise ValueError("This request reference was already used for another transaction.")
        return WeighedPackage.objects.filter(run=key, warehouse=warehouse, variant=variant).order_by("pk").first()

    source = None
    if source_code:
        if variant.prevent_repack:
            raise ValueError("Repacking is disabled for this product.")
        source = WeighedPackage.objects.select_for_update().filter(
            code=source_code, warehouse=warehouse, variant=variant, mode="shelf").first()
        if not source or source.status != "shelf" or not source.reserved:
            raise ValueError("Source must be an available, reserved shelf package at this location.")
        weighing.check_package(source, warehouse, variant, lock=True)
        level = weighing.levels(warehouse, variant).filter(batch_id=source.batch_id).first()
        if not level or (level_id and str(level.pk) != level_id):
            raise ValueError("Select the source package's original lot.")
        level_id = str(level.pk)
        if source.expiry:
            if expiry and expiry > source.expiry.isoformat():
                raise ValueError("Replacement expiry cannot exceed the source package expiry.")
            expiry = expiry or source.expiry.isoformat()
        weighing.release(source)
    elif not level_id:
        raise ValueError("Select the actual bulk stock lot.")

    run = PackageRepack.objects.create(key=key, warehouse=warehouse, variant=variant, source_package=source,
                                       operator=user, reason=reason, digest=digest)
    first = None
    for row in rows:
        pack = weighing.issue(warehouse, variant, user,
                              dict(row, mode="shelf", level=level_id, rate=rate, expiry=expiry), run=run.key)
        first = first or pack
    if source:
        from django.db.models import Sum
        outputs = WeighedPackage.objects.filter(run=run.key, warehouse=warehouse, variant=variant)
        if outputs.aggregate(total=Sum("reserved"))["total"] > source.reserved or sum(
                p.gross_g - p.tare_g for p in outputs) > source.gross_g - source.tare_g:
            raise ValueError("Outputs exceed the original package weight.")
        source.disposition, source.reason = "unpacked", reason
        source.closed_at, source.closed_by = timezone.now(), user
        source.save(update_fields=["disposition", "reason", "closed_at", "closed_by", "updated_at"])
    return first


def page(request, workspace, branch, warehouse, products):
    products = products.filter(pack_mode__in=["", "shelf"]).order_by("product__name", "pk")
    item = request.GET.get("item", "")
    variant = get_object_or_404(products, pk=item if re.fullmatch(r"[0-9]{1,18}", item) else 0) if item else None
    key = str(uuid4())
    error = ""
    if request.method == "POST":
        if not variant:
            raise PermissionDenied("Choose a source product.")
        key = request.POST.get("key", "")
        try:
            pack = repack(warehouse=warehouse, variant=variant, user=request.user,
                          key=key, rows=outputs_from(request.POST), reason=request.POST.get("reason", "").strip(),
                          rate=request.POST.get("rate", ""), level_id=request.POST.get("level", ""),
                          source_code=request.POST.get("source", "").strip(), expiry=request.POST.get("expiry", ""))
            return redirect(f"{request.path}?mode=shelf&ticket={pack.code}&run=1")
        except (ValueError, stock.StockError, forms.ValidationError) as exc:
            error = str(exc)
    return render(request, "sales/repacking.html", dict(
        branch=branch, location=warehouse, products=products[:500], item=variant, key=key, error=error,
        workspace_revision=workspace.revision, lots=weighing.levels(warehouse, variant) if variant else [],
        rows=range(1, MAX_ROWS + 1)))
