from django import forms

from apps.core.forms import BootstrapFormMixin

from .models import BusinessEntity, POSTerminal, Store, Warehouse

BUSINESS_ENTITY_FIELDS = [
    "code", "registered_name", "business_name", "tin", "tax_registration_status",
    "registered_address", "registered_city", "registered_province",
    "registered_postal_code", "registration_document_reference", "registration_verification_notes", "is_active",
]
STORE_FIELDS = [
    "name", "code", "business_entity", "branch_code", "is_head_office",
    "address", "city", "province", "postal_code", "phone", "email", "tin",
    "receipt_policy_enabled", "receipt_policy_text", "receipt_footer",
    "currency_symbol", "vat_rate", "prices_include_tax",
    "loyalty_amount_per_point", "allow_negative_stock", "is_default", "is_active",
    "require_digital_payment_proof", "registration_document_reference", "registration_verification_notes",
]
WAREHOUSE_FIELDS = ["store", "name", "code", "kind", "is_default", "is_active"]


class BusinessEntityForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = BusinessEntity
        fields = BUSINESS_ENTITY_FIELDS

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tax_status = self.fields["tax_registration_status"]
        tax_status.label = "BIR tax registration type"
        tax_status.help_text = (
            "Select the tax type shown on the taxpayer's BIR Certificate of Registration. "
            "Choose VAT registered or Non-VAT registered; an unspecified status cannot be verified."
        )
        # Keep the legacy database value for incomplete records, but do not offer
        # it as a valid selection in the registration form.
        tax_status.choices = [
            ("", "Select VAT / Non-VAT registration"),
            ("vat", "VAT registered"),
            ("non_vat", "Non-VAT registered"),
        ]
        tax_status.required = True
        tax_status.initial = (
            "" if self.instance.tax_registration_status == "unspecified"
            else self.instance.tax_registration_status
        )

        self.fields["registered_name"].label = "Registered taxpayer name"
        self.fields["registered_name"].help_text = (
            "Enter the exact registered name shown on the BIR Certificate of Registration."
        )
        self.fields["tin"].label = "Taxpayer Identification Number (TIN)"
        self.fields["tin"].required = True
        self.fields["tin"].help_text = "Enter the taxpayer's registered TIN."
        self.fields["registered_address"].label = "Registered taxpayer address"
        self.fields["registered_address"].required = True
        self.fields["registered_address"].help_text = (
            "Enter the registered address shown on the BIR Certificate of Registration."
        )
        self.fields["registration_document_reference"].label = "Supporting registration document reference"
        self.fields["registration_document_reference"].help_text = (
            "Internal reference to the checked BIR registration document. Required before marking this entity verified; "
            "this field does not upload or store the document."
        )
        self.fields["registration_verification_notes"].label = "Registration verification notes"
        self.fields["registration_verification_notes"].help_text = (
            "Optional internal notes about the identity/document check."
        )

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()

    def clean_tin(self):
        return self.cleaned_data["tin"].strip()


class StoreForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Store
        fields = STORE_FIELDS

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["business_entity"].queryset = BusinessEntity.objects.filter(is_active=True) | BusinessEntity.objects.filter(
            pk=self.instance.business_entity_id
        )
        self.fields["business_entity"].required = False
        self.fields["business_entity"].help_text = (
            "Select the registered taxpayer (Business Entity) shown on the BIR Certificate "
            "of Registration. Do not create a separate entity for each branch of the same taxpayer."
        )
        self.fields["registration_document_reference"].label = "Supporting branch registration document reference"
        self.fields["registration_document_reference"].help_text = (
            "Internal reference to the checked branch registration evidence. Required before branch verification; "
            "this field does not upload or store the document."
        )
        self.fields["registration_verification_notes"].label = "Branch verification notes"
        self.fields["registration_verification_notes"].help_text = (
            "Optional internal notes about the branch identity/document check."
        )
        self.fields["province"].label = "Registered branch province"
        self.fields["province"].help_text = "Province matching this branch's registered address."
        self.fields["city"].label = "Registered branch city / municipality"
        self.fields["city"].help_text = "City or municipality matching this branch's registered address."
        self.fields["branch_code"].label = "BIR branch code"
        self.fields["branch_code"].help_text = (
            "Enter the branch code exactly as registered with the BIR for this location. "
            "Do not use the internal store code."
        )
        self.fields["address"].label = "Registered branch address"
        self.fields["address"].help_text = (
            "Use the address registered with the BIR for this branch/location, not an "
            "informal delivery or warehouse address."
        )
        self.fields["tin"].help_text = (
            "Legacy store-level TIN fallback. For invoice identity, the assigned Business "
            "Entity's TIN is authoritative; avoid maintaining conflicting values here."
        )
        self.fields["vat_rate"].help_text = (
            "VAT rate used for VATable products. This does not change a product's tax classification; "
            "VAT-exempt and zero-rated products retain their respective treatment."
        )
        self.fields["prices_include_tax"].label = "Product prices include VAT"
        self.fields["prices_include_tax"].help_text = (
            "When enabled, VATable product selling prices already include VAT and the POS extracts "
            "the VAT portion. When disabled, the POS adds applicable VAT to VATable product prices. "
            "This setting does not automatically change catalog prices and applies to future sales."
        )
        self.fields["receipt_policy_enabled"].label = "Show exchange / return policy on receipt"
        self.fields["receipt_policy_text"].label = "Customer exchange / return policy"
        self.fields["receipt_policy_text"].help_text = (
            "Optional customer-facing policy, up to 1,000 characters. This is separate from "
            "BIR registration details and the thank-you footer."
        )

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()

    def clean_branch_code(self):
        return (self.cleaned_data.get("branch_code") or "").strip() or None

    def clean(self):
        cleaned = super().clean()
        entity = cleaned.get("business_entity")
        if cleaned.get("is_head_office") and not entity:
            self.add_error("business_entity", "Assign a registered business entity before marking this as its head office.")
        if cleaned.get("receipt_policy_enabled") and not (cleaned.get("receipt_policy_text") or "").strip():
            self.add_error("receipt_policy_text", "Enter the exchange / return policy or turn off its receipt display.")
        return cleaned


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


class POSTerminalForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = POSTerminal
        fields = [
            "store", "code", "name", "machine_identification_number",
            "machine_serial_number", "software_license_number",
            "is_default", "is_active",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current_store_id = self.instance.store_id
        stores = Store.objects.filter(is_active=True)
        if current_store_id:
            stores = stores | Store.objects.filter(pk=current_store_id)
        self.fields["store"].queryset = stores

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()
