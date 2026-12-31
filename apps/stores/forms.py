from pathlib import Path

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError

from apps.core.forms import BootstrapFormMixin

from .models import BusinessEntity, POSTerminal, Printer, Store, Warehouse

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



class RegistrationDocumentUploadField(forms.FileField):
    """Optional PDF or verified raster image, limited to the configured upload size."""

    allowed_extensions = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
    image_formats = {
        ".jpg": "JPEG",
        ".jpeg": "JPEG",
        ".png": "PNG",
        ".webp": "WEBP",
    }

    def clean(self, data, initial=None):
        uploaded = super().clean(data, initial)
        if not uploaded:
            return uploaded

        max_bytes = getattr(settings, "UPLOAD_MAX_BYTES", 5 * 1024 * 1024)
        if uploaded.size > max_bytes:
            raise ValidationError(
                f"File size must not exceed {max_bytes // (1024 * 1024)} MB."
            )

        extension = Path(uploaded.name).suffix.lower()
        if extension not in self.allowed_extensions:
            raise ValidationError("Upload a PDF, JPG, PNG, or WEBP document.")

        uploaded.seek(0)
        if extension == ".pdf":
            signature = uploaded.read(5)
            if signature != b"%PDF-":
                raise ValidationError("The uploaded file is not a valid PDF document.")
        else:
            try:
                image = Image.open(uploaded)
                actual_format = image.format
                image.verify()
            except (UnidentifiedImageError, OSError, ValueError):
                raise ValidationError("The uploaded image is invalid or corrupted.")
            expected_format = self.image_formats[extension]
            if actual_format != expected_format:
                raise ValidationError("The file content does not match its extension.")

        uploaded.seek(0)
        return uploaded



class BusinessEntityForm(BootstrapFormMixin, forms.ModelForm):
    registration_document_file = RegistrationDocumentUploadField(
        required=False,
        label="Supporting registration document (optional)",
        help_text="PDF, JPG, PNG or WEBP; maximum 5 MB. Uploading evidence does not automatically verify the entity.",
    )
    class Meta:
        model = BusinessEntity
        fields = BUSINESS_ENTITY_FIELDS

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.order_fields([
            "code", "registered_name", "business_name", "tin", "tax_registration_status",
            "registered_address", "registered_city", "registered_province", "registered_postal_code",
            "registration_document_reference", "registration_document_file",
            "registration_verification_notes", "is_active",
        ])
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
    registration_document_file = RegistrationDocumentUploadField(
        required=False,
        label="Supporting branch registration document (optional)",
        help_text="PDF, JPG, PNG or WEBP; maximum 5 MB. Uploading evidence does not automatically verify the branch.",
    )
    class Meta:
        model = Store
        fields = STORE_FIELDS
        widgets = {
            "receipt_footer": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.order_fields([
            "name", "code", "business_entity", "branch_code", "is_head_office",
            "address", "city", "province", "postal_code", "phone", "email", "tin",
            "receipt_policy_enabled", "receipt_policy_text", "receipt_footer",
            "currency_symbol", "vat_rate", "prices_include_tax", "loyalty_amount_per_point",
            "allow_negative_stock", "is_default", "is_active", "require_digital_payment_proof",
            "registration_document_reference", "registration_document_file", "registration_verification_notes",
        ])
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
        code = cleaned.get("code")
        if code and "business_entity" in cleaned and Store.objects.filter(
            business_entity=entity, code__iexact=code
        ).exclude(pk=self.instance.pk).exists():
            self.add_error("code", "This store code is already used in this business.")
        if cleaned.get("is_head_office") and not entity:
            self.add_error("business_entity", "Assign a registered business entity before marking this as its head office.")
        if cleaned.get("receipt_policy_enabled") and not (cleaned.get("receipt_policy_text") or "").strip():
            self.add_error("receipt_policy_text", "Enter the exchange / return policy or turn off its receipt display.")
        return cleaned


class BranchSetupForm(BootstrapFormMixin, forms.ModelForm):
    def clean(self):
        data = super().clean()
        store = data.get("store")
        if store and "business_entity" in self.fields:
            if str(store.business_entity_id or "legacy") != data.get("business_entity"):
                self.add_error("store", "Choose a branch belonging to the selected business.")
        return data


class WarehouseForm(BranchSetupForm):
    class Meta:
        model = Warehouse
        fields = WAREHOUSE_FIELDS

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["store"].queryset = Store.objects.filter(is_active=True) | Store.objects.filter(
            pk=self.instance.store_id
        )

        self.fields["code"].help_text = "Unique within this branch. Other branches can reuse the code."

    duplicate_code = "This location code is already used in this branch."

    def code_conflicts(self):
        store, code = self.cleaned_data.get("store"), self.cleaned_data.get("code")
        return bool(store and code and Warehouse.objects.filter(
            store=store, code=code,
        ).exclude(pk=self.instance.pk).exists())

    def clean(self):
        data = super().clean()
        if self.code_conflicts():
            self.add_error("code", self.duplicate_code)
        if self.instance.is_default and self.instance.is_active and not data.get("is_default"):
            self.add_error("is_default", "Choose another POS default location in this branch first.")
        elif data.get("is_default") and not data.get("is_active"):
            self.add_error("is_default", "The POS default location must be active.")
        return data

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()


PRINTER_FIELDS = ("printer_label", "receipt_format", "receipt_copies", "auto_print", "receipt_preview", "simulate_drawer")


class POSTerminalForm(BranchSetupForm):
    class Meta:
        model = POSTerminal
        fields = [
            "store", "code", "name", "machine_identification_number",
            "machine_serial_number", "software_license_number",
            "is_default", "is_active", *PRINTER_FIELDS,
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Older setup clients omit the complete printing section.
        if self.is_bound and not any(self.add_prefix(name) in self.data for name in PRINTER_FIELDS):
            for name in PRINTER_FIELDS:
                self.fields[name].disabled = True
        self.fields["printer_label"].widget.attrs["placeholder"] = "e.g. EPSONA84CE3 (L3250 Series)"
        current_store_id = self.instance.store_id
        stores = Store.objects.filter(is_active=True)
        if current_store_id:
            stores = stores | Store.objects.filter(pk=current_store_id)
        self.fields["store"].queryset = stores

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()


class PrinterForm(BranchSetupForm):
    class Meta:
        model = Printer
        fields = ["store", "name", "connection", "purpose", "receipt_format", "terminal", "drawer_pin", "is_active"]

    def __init__(self, *args, scope, selected, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["store"].queryset = scope.stores.filter(is_active=True)
        setup_hierarchy(scope.restrict(self), scope, selected)
        terminals = scope.terminals.filter(store__in=self.fields["store"].queryset).select_related("store")
        self.fields["terminal"].queryset = terminals
        self.fields["terminal"].empty_label = "Unassigned"
        self.fields["drawer_pin"].choices = [("", "Off"), *Printer._meta.get_field("drawer_pin").choices]
        self.terminal_branches = dict(terminals.values_list("pk", "store_id"))


class RegulatoryApprovalForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        from .models import RegulatoryApproval
        model = RegulatoryApproval
        fields = [
            "business_entity", "scope", "store", "terminal", "approval_type",
            "reference_number", "issued_on", "valid_from", "valid_until",
            "document_reference",
        ]
        widgets = {
            "issued_on": forms.DateInput(attrs={"type": "date"}),
            "valid_from": forms.DateInput(attrs={"type": "date"}),
            "valid_until": forms.DateInput(attrs={"type": "date"}),
            "document_reference": forms.TextInput(attrs={"autocomplete": "off"}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        store_id = getattr(user, "store_id", None)
        globally_scoped = user.has_perm("accounts.manage_settings")
        if store_id and not globally_scoped:
            stores = Store.objects.filter(pk=store_id)
            entities = BusinessEntity.objects.filter(stores__pk=store_id).distinct()
            allowed_terminals = POSTerminal.objects.filter(store_id=store_id)
        else:
            stores = Store.objects.all()
            entities = BusinessEntity.objects.all()
            allowed_terminals = POSTerminal.objects.all()

        from .setup_scope import regulatory_entities
        permitted = regulatory_entities(user)
        entities = entities.filter(pk__in=permitted)
        stores = stores.filter(business_entity__in=permitted)
        allowed_terminals = allowed_terminals.filter(store__in=stores)
        if self.instance.pk and not user.is_superuser and self.instance.business_entity.primary_owner_id:
            entities = entities.filter(pk=self.instance.business_entity_id)
            stores = stores.filter(business_entity__in=entities)
            allowed_terminals = allowed_terminals.filter(store__in=stores)

        # Keep the terminal choices tied to the selected branch. On edit, use
        # the saved branch; on POST, use the submitted branch. This prevents
        # terminals from other stores appearing in the approval form and also
        # makes a cross-store terminal ID an invalid form choice.
        selected_store_id = (
            self.data.get("store") if self.is_bound
            else getattr(self.instance, "store_id", None)
        )
        terminals = (
            allowed_terminals.filter(store_id=selected_store_id)
            if selected_store_id else allowed_terminals.none()
        )

        self.fields["business_entity"].queryset = entities
        self.fields["store"].queryset = stores
        self.fields["terminal"].queryset = terminals
        self.fields["store"].label = "Store / Branch"
        self.fields["terminal"].label = "POS Terminal"
        self.initial.setdefault("store", selected_store_id)
        self.initial.setdefault("terminal", getattr(self.instance, "terminal_id", None))
        self.fields["store"].widget.attrs["data-terminal-options-url"] = "/stores/api/regulatory-approvals/terminals/"
        self.fields["store"].empty_label = "Select a branch"
        self.fields["terminal"].empty_label = "Select a POS terminal"
        self.fields["business_entity"].empty_label = "Select registered taxpayer"
        self.fields["store"].required = False
        self.fields["terminal"].required = False
        self.fields["reference_number"].help_text = "Enter the authorization reference exactly as shown on the supporting document."
        self.fields["document_reference"].help_text = "Private/internal evidence reference only. Do not paste a public media URL."
        self.fields["approval_type"].help_text = "Use the authorization type/code applicable to this taxpayer and deployment."
        self.fields["scope"].help_text = "Choose the scope supported by the actual authorization. Do not duplicate a taxpayer-level approval for each terminal."

    def clean(self):
        cleaned = super().clean()
        scope = cleaned.get("scope")
        store = cleaned.get("store")
        terminal = cleaned.get("terminal")
        if scope == "taxpayer":
            cleaned["store"] = None
            cleaned["terminal"] = None
        elif scope == "branch":
            cleaned["terminal"] = None
            if not store:
                self.add_error("store", "Select a branch for branch-level approval.")
        elif scope == "terminal":
            if not store:
                self.add_error("store", "Select the branch that owns this terminal.")
            if not terminal:
                self.add_error("terminal", "Select the terminal covered by this approval.")
            elif store and terminal.store_id != store.pk:
                self.add_error("terminal", "The selected terminal does not belong to this branch.")
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        if commit:
            instance.save()
        return instance


def setup_hierarchy(form, scope, selected):
    """Use the scoped store field for both presentation and server-side validation."""
    from .business_choices import label
    if isinstance(form.instance, Store):
        field = form.fields["business_entity"]
        field.label = "Registered business"
        field.label_from_instance = label
        if not form.instance.pk and field.queryset.exists():
            field.required = True
        if selected and not form.instance.pk and field.queryset.filter(pk=selected.business_entity_id).exists():
            form.initial["business_entity"] = selected.business_entity_id
        return form

    field = form.fields["store"]
    field.label = "Store / branch"
    field.empty_label = "Select a branch"
    field.label_from_instance = lambda row: f"{row.name} ({row.code}) · {row.business_entity.registered_name if row.business_entity_id else 'Unassigned'}"
    parent = form.instance.store if form.instance.pk else selected
    entities = scope.entities.filter(is_active=True)
    if form.instance.pk:
        entities = scope.entities.filter(pk=parent.business_entity_id)
        field.queryset = field.queryset.filter(pk=parent.pk)
    stores = field.queryset.filter(business_entity__in=entities)
    if scope.platform:
        stores = stores | field.queryset.filter(business_entity=None)
    stores = stores.select_related("business_entity").order_by("name", "pk")
    options = [(str(b.pk), label(b)) for b in entities.order_by("registered_name", "pk")]
    form.branch_parents = {str(pk): str(business or "legacy") for pk, business in
                           stores.values_list("pk", "business_entity_id")}
    if "legacy" in form.branch_parents.values():
        options.append(("legacy", "Unassigned legacy branches"))
    if parent and str(parent.pk) not in form.branch_parents:
        parent = None
    initial = str(parent.business_entity_id or "legacy") if parent else ""
    if not initial and len(options) == 1:
        initial = options[0][0]
    form.fields["business_entity"] = forms.ChoiceField(
        label="Registered business", choices=[("", "Select a business"), *options],
        initial=initial, widget=forms.Select(attrs={"class": "form-select"}))
    if parent:
        form.initial["store"] = parent.pk
    field.queryset = stores
    form.order_fields(["business_entity", "store"])
    if form.is_bound:
        # Old unregistered installations submitted just a store ID.
        if "business_entity" not in form.data and options == [("legacy", "Unassigned legacy branches")]:
            form.data = form.data.copy()
            form.data["business_entity"] = "legacy"
    return form
