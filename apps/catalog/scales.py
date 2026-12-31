"""In-store EAN-13: two prefix digits, five PLU digits, five value digits, checksum."""
import re
from decimal import Decimal, ROUND_HALF_UP

from . import ean
from .business_scope import business_variants
from .models import ProductBarcode, ProductVariant


def validate_mode(product, mode):
    if mode and (not product.unit_for_sale.allow_decimal or product.made_to_order):
        raise ValueError("Choose a stocked product with a selling unit that allows decimals.")
    if mode == "weight" and product.unit_for_sale.abbreviation.strip().lower() not in ("kg", "kgs"):
        raise ValueError("Use kg as the selling unit for weighed products.")


class ScaleFormMixin:
    def clean(self):
        data = super().clean()
        product = getattr(self, "product", None) or self.instance.product
        mode = data.get("measure_mode")
        if (data.get("order_minutes") or 0) > 525600:
            self.add_error("order_minutes", "Enter at most 525600 minutes.")
        plu, prefix = data.get("scale_plu") or None, data.get("scale_prefix") or ""
        data["scale_plu"] = plu
        try:
            validate_mode(product, mode)
        except ValueError as exc:
            self.add_error("measure_mode", str(exc))
        if plu or prefix or data.get("scale_value"):
            if mode != "weight":
                self.add_error("measure_mode", "Select Weight for scale labels.")
            if not re.fullmatch(r"2[0-9]", prefix):
                self.add_error("scale_prefix", "Choose a two-digit in-store prefix from 20 to 29.")
            if not re.fullmatch(r"[0-9]{5}", plu or ""):
                self.add_error("scale_plu", "Enter five PLU digits including leading zeros.")
            if not data.get("scale_value"):
                self.add_error("scale_value", "Choose weight or price.")
            if plu and ProductVariant.objects.filter(
                    business_key=product.business_entity_id or 0, scale_prefix=prefix,
                    scale_plu=plu).exclude(pk=self.instance.pk).exists():
                self.add_error("scale_plu", "This prefix and PLU already identify another variant.")
            if data.get("selling_price", 0) <= 0:
                self.add_error("selling_price", "Set a positive retail price per kg.")
        return data


def total(price, grams):
    return (price * Decimal(grams) / 1000).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def decode_value(variant, value):
    validate_mode(variant.product, variant.measure_mode)
    price = variant.selling_price
    if not value or variant.measure_mode != "weight" or price <= 0:
        raise ValueError("Check the weight and scale settings.")
    if variant.scale_value == "weight":
        return value
    if variant.scale_value != "price":
        raise ValueError("Check the scale format.")
    # Only accept an amount that maps to exactly one whole gram at today's retail price.
    amount = Decimal(value) / 100
    grams = int((amount * 1000 / price).to_integral_value(rounding=ROUND_HALF_UP))
    if grams <= 0 or total(price, grams) != amount or any(
            total(price, grams + offset) == amount for offset in (-1, 1)):
        raise ValueError("Cannot verify label price. Reweigh and enter the actual weight.")
    return grams


def lookup(code, business_id, exact):
    if not business_id or not re.fullmatch(r"2[0-9]{12}", code):
        return exact, None
    variant = business_variants(ProductVariant.objects.select_related(
        "product__base_unit", "product__selling_unit"), business_id).filter(
        business_key=business_id, scale_prefix=code[:2], scale_plu=code[2:7]).first()
    if not variant:
        return exact, None
    if exact or ProductBarcode.objects.filter(business_key=business_id, code=code).exists() or (
            ProductVariant.objects.filter(business_key=business_id, sku=code).exists()):
        raise ValueError("Scale label conflicts with a barcode or SKU. Check the catalog.")
    if not variant.is_active or not variant.product.is_active or not ean.is_valid_ean13(code):
        raise ValueError("Invalid scale label. Check the product and check digit.")
    grams = decode_value(variant, int(code[7:12]))
    return variant, str(Decimal(grams).scaleb(-3))


def label(request, variant, back_url):
    from django.shortcuts import render
    raw = request.GET.get("kg", "").strip()
    context = dict(variant=variant, kg=raw, back_url=back_url)
    if raw:
        try:
            if not re.fullmatch(r"[0-9]{0,8}(?:\.[0-9]{1,3})?", raw):
                raise ValueError("Enter kilograms to three decimal places.")
            grams = int(Decimal(raw) * 1000)
            amount = total(variant.selling_price, grams)
            value = grams if variant.scale_value == "weight" else int(amount * 100)
            if not 1 <= value <= 99999:
                raise ValueError("The encoded weight or price must fit five digits and be positive.")
            body = f"{variant.scale_prefix}{variant.scale_plu}{value:05d}"
            code = body + ean.check_digit(body)
            match, qty = lookup(code, variant.business_key, None)
            if not match or match.pk != variant.pk or Decimal(qty) != Decimal(raw):
                raise ValueError("Check the PLU and label settings.")
            context.update(code=code, quantity=qty, amount=amount, barcode_svg=ean.svg(code))
        except ValueError as exc:
            context["error"] = str(exc)
    return render(request, "catalog/scale_label.html", context)
