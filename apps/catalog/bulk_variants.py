"""Bounded, reviewed size/color generation using the existing variant-create action."""
import re
from decimal import Decimal
from itertools import product as combinations

from django import forms
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils.text import slugify

from apps.audit_logs import services as audit
from apps.core.forms import BootstrapFormMixin
from .models import ProductBarcode, ProductVariant

MAX_VARIANTS = 100
SALT = "catalog.bulk-variants.v1"


def options(value):
    values = [" ".join(item.split()) for item in re.split(r"[,\n]+", value) if item.strip()]
    if any(len(item) > 40 or not slugify(item) for item in values):
        raise ValidationError("Use options up to 40 characters with a letter or number.")
    if len({item.casefold() for item in values}) != len(values):
        raise ValidationError("Remove duplicate options.")
    return values


class BulkVariantForm(BootstrapFormMixin, forms.Form):
    sizes = forms.CharField(required=False, max_length=1600, widget=forms.Textarea(attrs={"rows": 3,
        "placeholder": "S, M, L"}), help_text="Separate sizes with commas or new lines. Leave blank for color-only products.")
    colors = forms.CharField(required=False, max_length=1600, widget=forms.Textarea(attrs={"rows": 3,
        "placeholder": "White, Blue, Black"}), help_text="Enter one color per option. Leave blank for size-only products.")
    prefix = forms.RegexField(regex=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,23}$", max_length=24, label="SKU prefix",
                              help_text="The size and color codes are appended to this prefix.")
    selling_price = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0, label="Retail price")
    wholesale_price = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False)
    cost_price = forms.DecimalField(max_digits=14, decimal_places=4, min_value=0, required=False)

    def clean_sizes(self):
        return options(self.cleaned_data["sizes"])

    def clean_colors(self):
        return options(self.cleaned_data["colors"])

    def clean(self):
        data = super().clean()
        sizes, colors = data.get("sizes"), data.get("colors")
        if sizes is not None and colors is not None:
            if not sizes and not colors:
                raise ValidationError("Enter at least one size or color.")
            if max(1, len(sizes)) * max(1, len(colors)) > MAX_VARIANTS:
                raise ValidationError(f"Generate at most {MAX_VARIANTS} combinations at a time.")
        return data


def plan(product, data):
    if product.made_to_order or product.unit_for_sale.allow_decimal or product.variants.exclude(measure_mode="").exists():
        raise ValidationError("Use the individual variant editor for measured or made-to-order products.")
    old = list(product.variants.filter(business_key=product.business_entity_id).values("size", "color", "name", "sku"))
    existing = {(r["size"].casefold(), r["color"].casefold()): r for r in old}
    names = {r["name"].casefold() for r in old}
    rows, skus = [], set()
    for size, color in combinations(data["sizes"] or [""], data["colors"] or [""]):
        known = existing.get((size.casefold(), color.casefold()))
        if known:
            rows.append({"size": size, "color": color, "name": known["name"], "sku": known["sku"], "skip": True})
            continue
        name = " / ".join(filter(None, (size, color)))
        sku = "-".join([data["prefix"].upper(), *(slugify(x).upper() for x in (size, color) if x)])
        if len(sku) > 40 or sku in skus:
            raise ValidationError("Generated SKUs must be distinct and at most 40 characters. Shorten the prefix or options.")
        if name.casefold() in names:
            raise ValidationError(f"The variant name {name} already exists. Edit that variant or change the options.")
        skus.add(sku)
        names.add(name.casefold())
        rows.append(dict(size=size, color=color, name=name, sku=sku, skip=False))
    business = product.business_entity_id
    if skus and (ProductVariant.objects.filter(business_key=business).filter(
            Q(*(Q(sku__iexact=sku) for sku in sorted(skus)), _connector=Q.OR)).exists()
            or ProductBarcode.objects.filter(business_key=business).filter(
                Q(*(Q(code__iexact=sku) for sku in sorted(skus)), _connector=Q.OR)).exists()):
        raise ValidationError("A generated SKU is already used by another variant or barcode. Choose a different prefix.")
    return rows


def preview_data(request, scope, product, form, rows):
    prices = {k: str(form.cleaned_data.get(k) or Decimal("0")) for k in
              ("selling_price", "wholesale_price", "cost_price") if k in form.fields}
    return {"user": request.user.pk, "business": scope.business_id, "revision": scope.revision,
            "product": product.pk, "rows": rows, "prices": prices}


def editor(request, scope, product, *, can_cost):
    default = product.variants.filter(is_default=True, business_key=scope.business_id).first()
    prefix = slugify(default.sku if default else product.name).upper()[:24].rstrip("-_") or "PRD"
    form = BulkVariantForm(request.POST if request.method == "POST" else None,
                           initial={"prefix": prefix, "selling_price": default.selling_price if default else 0})
    if not can_cost:
        form.fields.pop("cost_price")
    rows, token = [], ""
    from .secure_products import _product_destination
    destination = _product_destination(product.pk, "variants")
    if request.method == "POST":
        if (request.FILES or set(request.GET) - {"bulk"} or request.GET.getlist("bulk") != ["1"]
                or set(request.POST) - set(form.fields) -
                    {"csrfmiddlewaretoken", "workspace_revision", "operation", "preview"}
                or request.POST.get("operation") not in {"preview", "create"}):
            raise PermissionDenied
        if form.is_valid():
            try:
                rows = plan(product, form.cleaned_data)
                data = preview_data(request, scope, product, form, rows)
                if request.POST["operation"] == "create":
                    try:
                        prior = signing.loads(request.POST.get("preview", ""), salt=SALT, max_age=900)
                    except signing.BadSignature:
                        raise ValidationError("Preview the combinations again before creating them.")
                    if data != prior:
                        raise ValidationError("The combinations or prices changed. Preview again before creating them.")
                    new = [row for row in rows if not row["skip"]]
                    if not new:
                        raise ValidationError("All requested combinations already exist.")
                    with transaction.atomic():
                        for row in new:
                            variant = ProductVariant.objects.create(product=product,
                                **{k: row[k] for k in ("name", "sku", "size", "color")},
                                **data["prices"])
                            audit.record(audit.Action.CREATE, "catalog", request=request, instance=variant,
                                         new={**{k: row[k] for k in ("name", "sku", "size", "color")}, **data["prices"]},
                                         message="Variant created from reviewed size/color batch")
                    messages.success(request, f"Created {len(new)} variants. Existing variants were not changed.")
                    return redirect(destination)
                token = signing.dumps(data, salt=SALT)
            except (ValidationError, IntegrityError) as exc:
                form.add_error(None, exc if isinstance(exc, ValidationError) else
                               "A variant or SKU changed. Review the existing variants and preview again.")
    return render(request, "catalog/bulk_variants.html", {
        "form": form, "product": product, "rows": rows, "preview": token,
        "new_count": sum(not row["skip"] for row in rows), "workspace_revision": scope.revision,
        "back_url": destination,
    })
