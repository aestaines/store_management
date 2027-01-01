from decimal import Decimal

from django import forms

from apps.expenses.validators import validate_receipt
from .models import FundAccount


class AccountForm(forms.Form):
    name = forms.CharField(max_length=100)
    kind = forms.ChoiceField(choices=FundAccount.Kind.choices)


class KeyForm(forms.Form):
    key = forms.UUIDField()


class FundingForm(KeyForm):
    account = forms.IntegerField(min_value=1, max_value=2**63-1)
    kind = forms.ChoiceField(choices=[("opening", "Opening balance"), ("capital", "Owner contribution"),
                                     ("loan", "Loan proceeds"), ("external", "Verified external receipts")])
    amount = forms.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    reference = forms.CharField(max_length=160)
    note = forms.CharField(max_length=255, required=False)


class TransferForm(FundingForm):
    kind = None
    account = None
    source = forms.IntegerField(min_value=1, max_value=2**63-1)
    destination = forms.IntegerField(min_value=1, max_value=2**63-1)


class ReconcileForm(forms.Form):
    account = forms.IntegerField(min_value=1, max_value=2**63-1)
    actual = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0)
    reference = forms.CharField(max_length=160)
    note = forms.CharField(max_length=255, required=False)


class AccountId(forms.Form):
    account = forms.IntegerField(min_value=1, max_value=2**63-1)


class ImportForm(KeyForm):
    account = forms.IntegerField(min_value=1, max_value=2**63-1)
    origin = forms.IntegerField(min_value=1, max_value=2**63-1)


class ExpenseRequestForm(KeyForm):
    category = forms.IntegerField(min_value=1, max_value=2**63-1)
    amount = forms.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    payee = forms.CharField(max_length=150)
    description = forms.CharField(max_length=255)


class ReviewForm(forms.Form):
    request_id = forms.IntegerField(min_value=1, max_value=2**63-1)
    decision = forms.ChoiceField(choices=[("approve", "Approve"), ("reject", "Reject")])
    drawer_allowed = forms.BooleanField(required=False)
    note = forms.CharField(max_length=255, required=False)


class PayForm(KeyForm):
    request_id = forms.IntegerField(min_value=1, max_value=2**63-1)
    account = forms.IntegerField(min_value=1, max_value=2**63-1)
    reference = forms.CharField(max_length=160)
    receipt = forms.FileField(required=False, validators=[validate_receipt])
