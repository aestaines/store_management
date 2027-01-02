from datetime import timedelta

from django import forms
from django.utils import timezone

from .models import OrderRequest


class SubmitForm(forms.Form):
    revision = forms.UUIDField(widget=forms.HiddenInput)
    kind = forms.ChoiceField(choices=[(OrderRequest.Kind.ORDER, "Place order"), (OrderRequest.Kind.RFQ, "Request quotation")], initial=OrderRequest.Kind.ORDER)
    price_token = forms.CharField(max_length=128, required=False, widget=forms.HiddenInput)
    agree_price = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={"class": "form-check-input"}))
    method = forms.ChoiceField(choices=OrderRequest.Method.choices)
    requested_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    contact = forms.CharField(max_length=100)
    address = forms.CharField(max_length=300, required=False, widget=forms.Textarea(attrs={"rows": 2}))
    note = forms.CharField(max_length=500, required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, settings_row, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].widget.attrs["class"] = "form-select"
        self.fields["method"].choices = self.fields["method"].widget.choices = [
            (key, label) for key, label in OrderRequest.Method.choices
            if (key == OrderRequest.Method.PICKUP and settings_row.pickup)
            or (key == OrderRequest.Method.DELIVERY and settings_row.delivery)
        ]
        self.fields["method"].widget.attrs["class"] = "form-select"
        self.fields["requested_date"].widget.attrs.update(
            min=timezone.localdate().isoformat(), max=(timezone.localdate() + timedelta(days=365)).isoformat())
        for key in ("requested_date", "contact", "address", "note"):
            self.fields[key].widget.attrs["class"] = "form-control"

    def clean(self):
        values = super().clean()
        date = values.get("requested_date")
        if date and not timezone.localdate() <= date <= timezone.localdate() + timedelta(days=365):
            self.add_error("requested_date", "Choose a date within the next year.")
        if values.get("kind") == OrderRequest.Kind.ORDER and not values.get("agree_price"):
            self.add_error("agree_price", "Agree to the displayed product prices before placing the order.")
        if values.get("method") == OrderRequest.Method.DELIVERY:
            if not date:
                self.add_error("requested_date", "Choose your requested delivery date.")
            if not values.get("address"):
                self.add_error("address", "Enter a delivery address.")
        else:
            values["address"] = ""
        return values
