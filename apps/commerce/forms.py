from datetime import timedelta

from django import forms
from django.utils import timezone

from .models import OrderRequest, PaymentMethod
from . import payments, tracking


class SubmitForm(forms.Form):
    revision = forms.UUIDField(widget=forms.HiddenInput)
    kind = forms.ChoiceField(choices=[(OrderRequest.Kind.ORDER, "Place order"), (OrderRequest.Kind.RFQ, "Request quotation")], initial=OrderRequest.Kind.ORDER)
    price_token = forms.CharField(max_length=128, required=False, widget=forms.HiddenInput)
    agree_price = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={"class": "form-check-input"}))
    method = forms.ChoiceField(choices=OrderRequest.Method.choices)
    payment_method = forms.ChoiceField(required=False)
    requested_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    contact = forms.CharField(max_length=100)
    address = forms.CharField(max_length=300, required=False, widget=forms.Textarea(attrs={"rows": 2}))
    delivery_latitude = forms.CharField(max_length=20, required=False)
    delivery_longitude = forms.CharField(max_length=20, required=False)
    note = forms.CharField(max_length=500, required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, settings_row, connection=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.payment_choices = payments.choices(settings_row, connection, settings_row.branch)
        self.fields["payment_method"].choices = [(choice["key"], choice["label"]) for choice in self.payment_choices]
        self.fields["kind"].widget.attrs["class"] = "form-select"
        self.fields["method"].choices = self.fields["method"].widget.choices = [
            (key, label) for key, label in OrderRequest.Method.choices
            if (key == OrderRequest.Method.PICKUP and settings_row.pickup)
            or (key == OrderRequest.Method.DELIVERY and settings_row.delivery)
        ]
        self.fields["method"].widget.attrs["class"] = "form-select"
        self.fields["requested_date"].widget.attrs.update(
            min=timezone.localdate().isoformat(), max=(timezone.localdate() + timedelta(days=365)).isoformat())
        for key in ("requested_date", "contact", "address", "note", "delivery_latitude", "delivery_longitude"):
            self.fields[key].widget.attrs["class"] = "form-control"

    def clean(self):
        values = super().clean()
        if values.get("kind") == OrderRequest.Kind.ORDER:
            method = values.get("payment_method")
            fulfillment = values.get("method")
            if "payment_method" not in self.data:
                # Compatibility for existing cash checkout clients.
                method = PaymentMethod.COD if fulfillment == "delivery" else PaymentMethod.CASH_PICKUP
            if method not in dict(self.fields["payment_method"].choices) or not payments.match_fulfillment(method, fulfillment):
                self.add_error("payment_method", "Select an available payment method for your order.")
            else:
                values["payment_method"] = method
        else:
            values["payment_method"] = ""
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
            try:
                values["delivery_destination"] = tracking.coordinates(values.get("delivery_latitude"), values.get("delivery_longitude"))
            except forms.ValidationError as exc:
                self.add_error("delivery_latitude", exc)
        else:
            values["address"] = ""
            values["delivery_destination"] = {}
        return values
