from django import forms
from apps.purchases.models import PurchasePayment
from apps.treasury.forms import KeyForm

from decimal import Decimal


def identifier():
    return forms.IntegerField(min_value=1, max_value=2**63-1)


def amount():
    return forms.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))


class DueForm(forms.Form):
    order = identifier()
    due_on = forms.DateField()


class SettlementForm(KeyForm):
    order = identifier()
    account = identifier()
    amount = amount()
    method = forms.ChoiceField(choices=PurchasePayment.Method.choices)
    reference = forms.CharField(max_length=80)
    note = forms.CharField(max_length=255, required=False)


class RegisterForm(forms.Form):
    customer = identifier()
    reference = forms.CharField(max_length=100)
    issued_on = forms.DateField()
    due_on = forms.DateField()
    amount = amount()
    note = forms.CharField(max_length=255)


class CollectionForm(KeyForm):
    receivable = identifier()
    account = identifier()
    amount = amount()
    reference = forms.CharField(max_length=80)
    note = forms.CharField(max_length=255, required=False)
