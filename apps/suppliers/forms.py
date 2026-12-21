from django import forms

from apps.catalog.models import ProductVariant
from apps.catalog.widgets import VariantPickerWidget
from apps.core.forms import BootstrapFormMixin

from .models import Supplier, SupplierProduct

SUPPLIER_FIELDS = ["name", "contact_person", "email", "phone", "address", "tin", "payment_terms", "notes", "is_active"]


class SupplierForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Supplier
        fields = SUPPLIER_FIELDS


class SupplierProductForm(BootstrapFormMixin, forms.ModelForm):
    variant = forms.ModelChoiceField(queryset=ProductVariant.objects.select_related("product"),
                                     widget=VariantPickerWidget(unit="purchase"), label="Product")

    class Meta:
        model = SupplierProduct
        fields = ["variant", "supplier_sku", "last_cost", "lead_time_days"]

    def __init__(self, *args, supplier, **kwargs):
        super().__init__(*args, **kwargs)
        self.supplier = supplier
        field = self.fields["variant"]
        field.queryset = field.queryset.filter(product__business_entity_id=supplier.business_entity_id)
        field.widget.variant_queryset = field.queryset

    def clean_variant(self):
        variant = self.cleaned_data["variant"]
        if SupplierProduct.objects.filter(supplier=self.supplier, variant=variant).exists():
            raise forms.ValidationError("This product is already in the supplier's catalogue.")
        return variant

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.supplier = self.supplier
        obj.save()
        return obj
