from decimal import Decimal

from django import forms
from django.db import transaction

from apps.core.forms import BootstrapFormMixin

from . import ean
from .models import (Brand, Category, Product, ProductBarcode, ProductVariant, Subcategory, UnitConversion,
                     UnitOfMeasurement)
from .services import (generate_internal_barcode, generate_sku, set_primary_barcode)
from .models import code_validator

CATEGORY_FIELDS = ["name", "code", "description", "is_active"]
SUBCATEGORY_FIELDS = ["category", "name", "description", "is_active"]
BRAND_FIELDS = ["name", "description", "is_active"]
UNIT_FIELDS = ["name", "abbreviation", "allow_decimal", "is_active"]
PRODUCT_FIELDS = ["name", "description", "category", "subcategory", "brand", "base_unit", "purchase_unit",
                  "selling_unit", "tax_type", "is_sc_pwd_20_eligible", "is_bnpc_5_eligible",
                  "min_stock_level", "reorder_level", "track_expiry", "track_batches", "is_active"]


class UpperCharField(forms.CharField):
    """Text field that upper-cases what was typed before it is validated."""

    def to_python(self, value):
        value = super().to_python(value)
        return value.upper() if value else value


class CategoryForm(BootstrapFormMixin, forms.ModelForm):
    code = UpperCharField(max_length=6, validators=[code_validator],
                          help_text="Short code used in generated SKUs, e.g. RICE.")

    class Meta:
        model = Category
        fields = ["name", "code", "description", "image", "is_active"]


class SubcategoryForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Subcategory
        fields = SUBCATEGORY_FIELDS


class BrandForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Brand
        fields = ["name", "description", "logo", "is_active"]


class UnitForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = UnitOfMeasurement
        fields = UNIT_FIELDS


class ConversionForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = UnitConversion
        fields = ["from_unit", "to_unit", "factor"]
        help_texts = {"factor": "How many of the 'to' unit make 1 of the 'from' unit. Example: 1 Case = 24 Bottle."}

    def __init__(self, *args, product=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.product = product

    def clean(self):
        data = super().clean()
        a, b = data.get("from_unit"), data.get("to_unit")
        if a and b and a == b:
            raise forms.ValidationError("Choose two different units.")
        if a and b:
            dupe = UnitConversion.objects.filter(from_unit=a, to_unit=b, product=self.product).exists()
            reverse = UnitConversion.objects.filter(from_unit=b, to_unit=a, product=self.product).exists()
            if dupe or reverse:
                raise forms.ValidationError("A conversion between these units already exists. Delete it first to change it.")
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.product = self.product
        if commit:
            obj.save()
        return obj


class SubcategoryChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.category.name} \u203a {obj.name}"


class _PriceBarcodeMixin:
    """Barcode/SKU checks shared by the product and variant forms."""

    @property
    def business_id(self):
        product = self.product if hasattr(self, "product") else self.instance
        return product.business_entity_id

    def _check_barcode(self, code, variant):
        if not code:
            return code
        clash = ProductBarcode.objects.filter(code=code, business_key=self.business_id or 0)
        if variant is not None and variant.pk:
            clash = clash.exclude(variant=variant)
        if clash.exists():
            raise forms.ValidationError("This barcode is already used by another product.")
        return code


class ProductForm(_PriceBarcodeMixin, BootstrapFormMixin, forms.ModelForm):
    subcategory = SubcategoryChoice(queryset=Subcategory.objects.select_related("category").filter(is_active=True), required=False)
    sku = forms.CharField(label="SKU", max_length=40, required=False, help_text="Leave blank to generate one automatically.")
    barcode = forms.CharField(max_length=64, required=False, help_text="Scan or type the printed barcode.")
    generate_barcode = forms.BooleanField(required=False, label="Generate an internal barcode (EAN-13) for me")
    cost_price = forms.DecimalField(label="Cost price (per base unit)", max_digits=14, decimal_places=4,
                                    min_value=0, initial=0, required=False,
                                    widget=forms.NumberInput(attrs={'step': 0.25}))
    selling_price = forms.DecimalField(label="Selling price (per selling unit)", max_digits=14, decimal_places=2, min_value=0,
                                       widget=forms.NumberInput(attrs={'step': 0.25}))
    wholesale_price = forms.DecimalField(label="Wholesale price (per selling unit)", max_digits=14, decimal_places=2,
                                         min_value=0, initial=0, required=False,
                                         widget=forms.NumberInput(attrs={'step': 0.25}),
                                         help_text="Leave 0 if there is no separate wholesale price.")

    field_order = ["name", "description", "category", "subcategory", "brand", "sku", "barcode", "generate_barcode",
                   "base_unit", "purchase_unit", "selling_unit", "cost_price", "selling_price", "wholesale_price",
                   "tax_type", "is_sc_pwd_20_eligible", "is_bnpc_5_eligible", "min_stock_level",
                   "reorder_level", "track_expiry", "track_batches", "image", "is_active"]

    class Meta:
        model = Product
        fields = PRODUCT_FIELDS + ["image"]

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)

        self.user = user
        for field in ("category", "brand", "base_unit", "purchase_unit", "selling_unit"):
            self.fields[field].queryset = self.fields[field].queryset.filter(
                business_entity_id=self.instance.business_entity_id
            )
        self.can_edit_cost = user is None or user.has_perm(
            "accounts.view_cost_price"
        )

        self.variant = (
            self.instance.default_variant
            if self.instance.pk else None
        )

        if not self.can_edit_cost:
            del self.fields["cost_price"]

        # Only show subcategories belonging to the selected category.
        category_id = None

        if self.is_bound:
            category_id = self.data.get("category")
        elif self.instance.pk:
            category_id = self.instance.category_id

        subcategories = Subcategory.objects.select_related("category").filter(
            is_active=True, category__business_entity_id=self.instance.business_entity_id
        )

        if category_id:
            subcategories = subcategories.filter(
                category_id=category_id
            )
        else:
            subcategories = subcategories.none()

        self.fields["subcategory"].queryset = subcategories

        if self.variant:
            self.fields["sku"].initial = self.variant.sku
            self.fields["barcode"].initial = self.variant.primary_barcode
            self.fields["selling_price"].initial = self.variant.selling_price
            self.fields["wholesale_price"].initial = (
                self.variant.wholesale_price
            )

            if self.can_edit_cost:
                self.fields["cost_price"].initial = (
                    self.variant.cost_price
                )
    def clean(self):
        data = super().clean()
        category, sub = data.get("category"), data.get("subcategory")
        if category and sub and sub.category_id != category.pk:
            self.add_error("subcategory", "This subcategory does not belong to the selected category.")
        return data

    def clean_sku(self):
        sku = self.cleaned_data["sku"].strip().upper()
        if sku:
            clash = ProductVariant.objects.filter(sku=sku, business_key=self.business_id or 0)
            if self.variant:
                clash = clash.exclude(pk=self.variant.pk)
            if clash.exists():
                raise forms.ValidationError("This SKU is already in use.")
        return sku

    def clean_barcode(self):
        return self._check_barcode(self.cleaned_data["barcode"].strip(), self.variant)

    def save(self, commit=True):
        with transaction.atomic():
            product = super().save(commit=False)
            product.save()
            cd = self.cleaned_data
            variant = self.variant
            if variant is None:
                variant = ProductVariant(product=product, name="Standard", is_default=True)
                variant.sku = cd.get("sku") or generate_sku(product.category, business_entity_id=self.business_id)
            elif cd.get("sku"):
                variant.sku = cd["sku"]
            variant.selling_price = cd["selling_price"]
            variant.wholesale_price = cd.get("wholesale_price") or Decimal("0")
            if self.can_edit_cost and cd.get("cost_price") is not None:
                variant.cost_price = cd["cost_price"]
            variant.is_active = product.is_active
            variant.save()
            code = cd.get("barcode")
            if not code and cd.get("generate_barcode") and not variant.barcodes.exists():
                code = generate_internal_barcode(business_entity_id=self.business_id)
            if code or (self.variant and "barcode" in self.changed_data):
                set_primary_barcode(variant, code)
            self.variant = variant
        return product


class VariantForm(_PriceBarcodeMixin, BootstrapFormMixin, forms.ModelForm):
    sku = forms.CharField(label="SKU", max_length=40, required=False, help_text="Leave blank to generate one.")
    barcode = forms.CharField(max_length=64, required=False)
    generate_barcode = forms.BooleanField(required=False, label="Generate an internal barcode (EAN-13) for me")

    class Meta:
        model = ProductVariant
        fields = ["name", "sku", "barcode", "generate_barcode", "cost_price", "selling_price", "wholesale_price", "image", "is_active"]

    def __init__(self, *args, product, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.product = product
        self.can_edit_cost = user is None or user.has_perm("accounts.view_cost_price")
        if not self.can_edit_cost:
            del self.fields["cost_price"]
        if self.instance.pk:
            self.fields["barcode"].initial = self.instance.primary_barcode

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        clash = ProductVariant.objects.filter(product=self.product, name__iexact=name).exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError("This product already has a variant with that name.")
        return name

    def clean_sku(self):
        sku = self.cleaned_data["sku"].strip().upper()
        if sku and ProductVariant.objects.filter(sku=sku, business_key=self.business_id or 0).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This SKU is already in use.")
        return sku

    def clean_barcode(self):
        return self._check_barcode(self.cleaned_data["barcode"].strip(), self.instance if self.instance.pk else None)

    def save(self, commit=True):
        with transaction.atomic():
            variant = super().save(commit=False)
            variant.product = self.product
            variant.sku = self.cleaned_data.get("sku") or variant.sku or generate_sku(self.product.category, business_entity_id=self.business_id)
            variant.save()
            code = self.cleaned_data.get("barcode")
            if not code and self.cleaned_data.get("generate_barcode") and not variant.barcodes.exists():
                code = generate_internal_barcode(business_entity_id=self.business_id)
            if code or "barcode" in self.changed_data:
                set_primary_barcode(variant, code)
        return variant


class BarcodeForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ProductBarcode
        fields = ["code"]

    def clean_code(self):
        code = self.cleaned_data["code"].strip()
        if ProductBarcode.objects.filter(code=code, business_key=self.instance.variant.business_key).exists():
            raise forms.ValidationError("This barcode is already used.")
        return code


class ImportForm(BootstrapFormMixin, forms.Form):
    file = forms.FileField(label="CSV or Excel file (.csv, .xlsx)")

    def clean_file(self):
        f = self.cleaned_data["file"]
        name = f.name.lower()
        if not (name.endswith(".csv") or name.endswith(".xlsx")):
            raise forms.ValidationError("Upload a .csv or .xlsx file.")
        from django.conf import settings

        if f.size > settings.UPLOAD_MAX_BYTES:
            raise forms.ValidationError("The file is larger than 5 MB.")
        return f
