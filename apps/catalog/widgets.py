from django import forms
from django.urls import reverse
from django.utils.html import format_html


class VariantPickerWidget(forms.Widget):
    """Search-as-you-type product picker. Submits the chosen variant's id."""

    def __init__(self, unit="base", attrs=None):
        super().__init__(attrs)
        self.unit = unit

    def value_from_datadict(self, data, files, name):
        return data.get(name)

    def render(self, name, value, attrs=None, renderer=None):
        from .models import ProductVariant

        field_id = (attrs or {}).get("id", f"id_{name}")
        label = ""
        if value:
            try:
                variants = getattr(self, "variant_queryset", ProductVariant.objects)
                variant = variants.select_related("product").filter(pk=value).first()
            except (TypeError, ValueError):
                variant = None
            if variant:
                label = f"{variant.display_name} ({variant.sku})"
        return format_html(
            '<div class="js-variant-picker position-relative" data-url="{}" data-unit="{}">'
            '<input type="hidden" name="{}" id="{}" value="{}" class="vp-id">'
            '<input type="text" class="form-control vp-text" value="{}" autocomplete="off" '
            'placeholder="Scan a barcode or type a product name / SKU">'
            '<div class="list-group position-absolute w-100 shadow vp-results" style="z-index:20"></div></div>',
            reverse("catalog:api_variant_search"), self.unit, name, field_id, value or "", label,
        )
