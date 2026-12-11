
from django import forms

from apps.core.forms import BootstrapFormMixin

from .models import Customer


CUSTOMER_FIELDS = [
    "name",
    "phone",
    "email",
    "address",
    "discount_percent",
    "statutory_discount_type",
    "statutory_id_last4",
    "statutory_id_verified",
    "notes",
    "is_active",
]


class CustomerForm(BootstrapFormMixin, forms.ModelForm):

    class Meta:
        model = Customer
        fields = CUSTOMER_FIELDS

    def clean(self):
        cleaned_data = super().clean()

        discount_type = cleaned_data.get("statutory_discount_type")
        verified = cleaned_data.get("statutory_id_verified")

        if verified and not discount_type:
            self.add_error(
                "statutory_id_verified",
                "Select a statutory discount type before verifying an ID.",
            )

        return cleaned_data
