from django import forms

from apps.core.forms import BootstrapFormMixin

from .models import Store, Warehouse

STORE_FIELDS = ["name", "code", "address", "city", "phone", "email", "tin", "receipt_footer",
                "currency_symbol", "vat_rate", "prices_include_tax",
                "loyalty_amount_per_point", "allow_negative_stock", "is_default", "is_active",
                "require_digital_payment_proof"]
WAREHOUSE_FIELDS = ["store", "name", "code", "kind", "is_default", "is_active"]


class StoreForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Store
        fields = STORE_FIELDS

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()


class WarehouseForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Warehouse
        fields = WAREHOUSE_FIELDS

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["store"].queryset = Store.objects.filter(is_active=True) | Store.objects.filter(
            pk=self.instance.store_id
        )

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()
