import datetime as dt
from decimal import Decimal

from django import forms

from apps.core.forms import BootstrapFormMixin
from .scope import PurchaseScope
from apps.stores.models import Warehouse
from apps.suppliers.models import Supplier

from .models import PurchasePayment


class OrderForm(BootstrapFormMixin, forms.Form):
    supplier = forms.ModelChoiceField(queryset=Supplier.objects.filter(is_active=True))
    warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.none(), label="Deliver to")
    order_date = forms.DateField(initial=dt.date.today, widget=forms.DateInput(attrs={"type": "date"}))
    expected_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    discount_amount = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0, initial=0, required=False, widget=forms.NumberInput(attrs={'step': 1}))
    tax_rate = forms.DecimalField(label="Tax rate (%)", max_digits=5, decimal_places=2, min_value=0, max_value=100,
                                  initial=0, required=False, help_text="Use 12 if the supplier charges VAT on top of the costs.",
                                  widget=forms.NumberInput(attrs={'step': 1}))
    notes = forms.CharField(max_length=255, required=False)

    def __init__(self, *args, user, branch=None, **kwargs):
        super().__init__(*args, **kwargs)
        scope = PurchaseScope(user, branch=branch)
        self.fields["warehouse"].queryset = scope.warehouses.filter(is_active=True, store__is_active=True).select_related("store")
        self.fields["supplier"].queryset = scope.suppliers.filter(is_active=True)
        # editing: keep a supplier that was deactivated since the draft was made
        if branch is None and self.initial.get("supplier"):
            self.fields["supplier"].queryset = scope.suppliers.filter(is_active=True) | scope.suppliers.filter(pk=self.initial["supplier"])

    def clean_discount_amount(self):
        return self.cleaned_data.get("discount_amount") or Decimal("0")

    def clean_tax_rate(self):
        return self.cleaned_data.get("tax_rate") or Decimal("0")


class PaymentForm(BootstrapFormMixin, forms.Form):
    amount = forms.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    method = forms.ChoiceField(choices=PurchasePayment.Method.choices)
    reference = forms.CharField(max_length=80, required=False, label="Reference (check no., transfer ref.)")
    paid_on = forms.DateField(initial=dt.date.today, widget=forms.DateInput(attrs={"type": "date"}), label="Date paid")
    note = forms.CharField(max_length=255, required=False)


class ReturnForm(BootstrapFormMixin, forms.Form):
    supplier = forms.ModelChoiceField(queryset=Supplier.objects.all())
    warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.none(), label="Take stock from")
    reason = forms.CharField(max_length=255)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        scope = PurchaseScope(user)
        self.fields["warehouse"].queryset = scope.warehouses.filter(is_active=True, store__is_active=True).select_related("store")
        self.fields["supplier"].queryset = scope.suppliers
