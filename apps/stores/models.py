from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.db import models, transaction

from apps.core.models import TimeStampedModel
from .storage import PrivateRegistrationDocumentStorage


class BusinessType(models.TextChoices):
    GROCERY = "grocery", "Grocery / Supermarket / Convenience Store"
    GENERAL_RETAIL = "general_retail", "General Merchandise / Retail"
    RESTAURANT = "restaurant", "Restaurant / Food Business"
    MIXED = "mixed", "Mixed Business"

class TaxRegistrationStatus(models.TextChoices):
    UNSPECIFIED = "unspecified", "Not specified"
    VAT = "vat", "VAT registered"
    NON_VAT = "non_vat", "Non-VAT registered"


class RegistrationVerificationStatus(models.TextChoices):
    UNVERIFIED = "unverified", "Not verified"
    VERIFIED = "verified", "Verified"


class BusinessEntity(TimeStampedModel):
    """A registered taxpayer that may operate one or more business locations."""

    code = models.CharField(max_length=20, unique=True)
    registered_name = models.CharField(max_length=255)
    business_name = models.CharField(max_length=255, blank=True)
    tin = models.CharField("Taxpayer Identification Number (TIN)", max_length=30, blank=True)
    tax_registration_status = models.CharField(
        max_length=20,
        choices=TaxRegistrationStatus.choices,
        default=TaxRegistrationStatus.UNSPECIFIED,
    )
    registered_address = models.CharField(max_length=255, blank=True)
    registered_city = models.CharField(max_length=100, blank=True)
    registered_province = models.CharField(max_length=100, blank=True)
    registered_postal_code = models.CharField(max_length=12, blank=True)
    registration_verification_status = models.CharField(
        max_length=12, choices=RegistrationVerificationStatus.choices,
        default=RegistrationVerificationStatus.UNVERIFIED,
    )
    registration_document_reference = models.CharField(
        max_length=255, blank=True,
        help_text="Internal reference to supporting registration evidence. Do not enter a public file URL.",
    )
    registration_verification_notes = models.TextField(max_length=1000, blank=True)
    registration_verified_at = models.DateTimeField(null=True, blank=True)
    registration_verified_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="verified_business_entities",
    )
    is_active = models.BooleanField(default=True)
    primary_owner = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="owned_business_entities",
        help_text="The designated primary owner. Existing businesses remain unassigned until ownership is explicitly established.",
    )

    IDENTITY_FIELDS = (
        "registered_name", "business_name", "tin", "tax_registration_status",
        "registered_address", "registered_city", "registered_province", "registered_postal_code",
        "registration_document_reference",
    )

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        changed = False
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).values(*self.IDENTITY_FIELDS).first()
            changed = previous and any(
                previous[field] != getattr(self, field)
                for field in self.IDENTITY_FIELDS
                if update_fields is None or field in update_fields
                or field.removesuffix("_id") in update_fields
            )
            if changed and self.registration_verification_status == RegistrationVerificationStatus.VERIFIED:
                self.registration_verification_status = RegistrationVerificationStatus.UNVERIFIED
                self.registration_verified_at = None
                self.registration_verified_by = None
                if update_fields is not None:
                    kwargs["update_fields"] = set(update_fields) | {
                        "registration_verification_status", "registration_verified_at", "registration_verified_by",
                    }
        super().save(*args, **kwargs)
        if changed:
            # Branch identity depends on the taxpayer record; it must be
            # rechecked whenever the registered taxpayer identity changes.
            Store.objects.filter(
                business_entity_id=self.pk,
                registration_verification_status=RegistrationVerificationStatus.VERIFIED,
            ).update(
                registration_verification_status=RegistrationVerificationStatus.UNVERIFIED,
                registration_verified_at=None,
                registration_verified_by=None,
            )

    class Meta:
        ordering = ["registered_name", "code"]
        verbose_name_plural = "business entities"

    def __str__(self):
        return self.business_name or self.registered_name


class Store(TimeStampedModel):
    name = models.CharField(max_length=150)
    code = models.CharField(max_length=20)
    # NULL tenant IDs do not participate in composite uniqueness on MySQL.
    unassigned_code = models.GeneratedField(
        expression=models.Case(models.When(business_entity__isnull=True, then=models.F("code"))),
        output_field=models.CharField(max_length=20), db_persist=True, unique=True, null=True,
    )
    business_entity = models.ForeignKey(
        BusinessEntity,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="stores",
        help_text="Registered taxpayer that owns this business location. Leave unassigned until verified.",
    )
    
    
    branch_code = models.CharField(
        max_length=5,
        blank=True,
        null=True,
        help_text="Registered BIR branch code for this location, if applicable.",
    )
    head_office_entity = models.OneToOneField(
        BusinessEntity,
        null=True,
        blank=True,
        editable=False,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="Database-enforced head-office ownership slot for this taxpayer.",
    )
    is_head_office = models.BooleanField(
        default=False,
        help_text="Identify the head office for the assigned registered taxpayer.",
    )
    province = models.CharField(max_length=100, blank=True)
    postal_code = models.CharField(max_length=12, blank=True)

    business_type = models.CharField(
        "Business type",
        max_length=20,
        choices=BusinessType.choices,
        default=BusinessType.MIXED,
        help_text="Used to configure business-specific POS features.",
    )

    address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    tin = models.CharField("Tax ID (TIN)", max_length=30, blank=True)
    registration_verification_status = models.CharField(
        max_length=12, choices=RegistrationVerificationStatus.choices,
        default=RegistrationVerificationStatus.UNVERIFIED,
    )
    registration_document_reference = models.CharField(
        max_length=255, blank=True,
        help_text="Internal reference to supporting branch-registration evidence. Do not enter a public file URL.",
    )
    registration_verification_notes = models.TextField(max_length=1000, blank=True)
    registration_verified_at = models.DateTimeField(null=True, blank=True)
    registration_verified_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="verified_stores",
    )
    receipt_policy_enabled = models.BooleanField(
        default=False,
        help_text="Show the store's customer exchange / return policy on printed receipts.",
    )
    receipt_policy_text = models.TextField(
        max_length=1000,
        blank=True,
        help_text="Customer-facing exchange / return policy. Do not enter BIR permit or registration details here.",
    )
    receipt_footer = models.CharField(max_length=255, default="Thank you for shopping with us!", blank=True)
    currency_symbol = models.CharField(max_length=5, default="₱")
    vat_rate = models.DecimalField("VAT rate (%)", max_digits=5, decimal_places=2, default=12)
    prices_include_tax = models.BooleanField(
        default=True, help_text="Selling prices already include VAT (usual for Philippine retail).",
    )
    loyalty_amount_per_point = models.DecimalField(
        "Spend per loyalty point", max_digits=10, decimal_places=2, default=100,
        help_text="Customers earn 1 point per this amount spent. Use 0 to switch loyalty points off.",
    )
    allow_negative_stock = models.BooleanField(
        default=False, help_text="Allow sales even when recorded stock is zero (not recommended).",
    )
    is_default = models.BooleanField(default=False, help_text="The store used when a user has none assigned.")
    is_active = models.BooleanField(default=True)
    require_digital_payment_proof = models.BooleanField(
        default=False,
        help_text="Require uploaded payment proof for GCash, Maya, and bank transfers."
    )

    class Meta:
        ordering = ["-is_default", "name"]
        constraints = [
            models.UniqueConstraint(fields=["business_entity", "code"], name="uniq_store_code_per_business"),
            models.UniqueConstraint(
                fields=["business_entity", "branch_code"],
                name="uniq_branch_code_per_business_entity",
            ),
        ]

    IDENTITY_FIELDS = (
        "business_entity_id", "branch_code", "is_head_office",
        "address", "city", "province", "postal_code", "tin", "registration_document_reference",
    )

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).values(*self.IDENTITY_FIELDS).first()
            changed = previous and any(
                previous[field] != getattr(self, field)
                for field in self.IDENTITY_FIELDS
                if update_fields is None or field in update_fields
                or field.removesuffix("_id") in update_fields
            )
            if changed and self.registration_verification_status == RegistrationVerificationStatus.VERIFIED:
                self.registration_verification_status = RegistrationVerificationStatus.UNVERIFIED
                self.registration_verified_at = None
                self.registration_verified_by = None
                if update_fields is not None:
                    kwargs["update_fields"] = set(update_fields) | {
                        "registration_verification_status", "registration_verified_at", "registration_verified_by",
                    }
        # Keep a nullable OneToOne slot in sync with the flag so MariaDB and
        # other databases can enforce one head office per taxpayer without
        # relying on unsupported conditional unique constraints.
        self.head_office_entity_id = self.business_entity_id if self.is_head_office else None
        if not self.branch_code:
            self.branch_code = None
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "branch_code" in update_fields:
            kwargs["update_fields"] = set(update_fields)
        if update_fields is not None and {"business_entity", "is_head_office"} & set(update_fields):
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"head_office_entity"}
        with transaction.atomic():
            if self.is_default:
                Store.objects.filter(business_entity_id=self.business_entity_id, is_default=True).exclude(pk=self.pk).update(is_default=False)
            super().save(*args, **kwargs)


class Warehouse(TimeStampedModel):
    class Kind(models.TextChoices):
        FLOOR = "floor", "Sales floor / shelf"
        BACKROOM = "backroom", "Back room / stockroom"
        WAREHOUSE = "warehouse", "Warehouse"

    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="warehouses")
    name = models.CharField(max_length=150)
    code = models.CharField(max_length=30)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.FLOOR)
    is_default = models.BooleanField(default=False, help_text="Used by the POS for this store.")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["store__name", "-is_default", "name"]
        constraints = [
            models.UniqueConstraint(fields=["store", "name"], name="uniq_warehouse_name_per_store"),
            models.UniqueConstraint(fields=["store", "code"], name="uniq_warehouse_code_per_store"),
        ]

    def __str__(self):
        return f"{self.store.name} - {self.name}"

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if self.is_default:
                Warehouse.objects.filter(store=self.store, is_default=True).exclude(pk=self.pk).update(is_default=False)
            super().save(*args, **kwargs)


class POSTerminal(TimeStampedModel):
    """A physical or logical POS machine operated at one store / branch."""

    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="terminals")
    printer_label = models.CharField("Printer name (reference only)", max_length=120, blank=True)
    FORMATS = [
        ("a4_80", "A4 · 80 mm receipt"), ("a4_58", "A4 · 58 mm receipt"),
        ("roll80", "80 mm roll"), ("roll58", "58 mm roll"), ("roll57", "57 mm roll"),
    ]
    receipt_format = models.CharField("Paper and receipt width", max_length=8, default="roll80", choices=FORMATS)
    receipt_copies = models.PositiveSmallIntegerField(default=1, choices=[(1, "1 copy"), (2, "2 copies"), (3, "3 copies")])
    auto_print = models.BooleanField("Print automatically after checkout", default=True)
    receipt_preview = models.BooleanField("Show receipt preview in POS", default=False)
    simulate_drawer = models.BooleanField("Show simulated drawer for cash payments", default=True)

    def printer_settings(self):
        settings = {name: getattr(self, name) for name in (
            "printer_label", "receipt_format", "receipt_copies", "auto_print", "receipt_preview", "simulate_drawer",
        )}
        profile = self.receipt_printer
        if profile:
            settings.update(profile_id=profile.pk, printer_label=profile.name, receipt_format=profile.receipt_format)
            if profile.drawer_pin:
                settings.update(drawer_pin=profile.drawer_pin, simulate_drawer=False)
        return settings

    @property
    def receipt_printer(self):
        if self.pk:
            return next((p for p in self.printers.all() if p.store_id == self.store_id
                         and p.is_active and p.purpose == "receipt"), None)

    code = models.CharField(max_length=20)
    name = models.CharField(max_length=100)
    machine_identification_number = models.CharField(
        max_length=50, blank=True,
        help_text="BIR-issued Machine Identification Number (MIN), when applicable.",
    )
    machine_serial_number = models.CharField(
        max_length=100, blank=True,
        help_text="Registered machine serial number, when applicable.",
    )
    software_license_number = models.CharField(
        max_length=100, blank=True,
        help_text="Software license number for an applicable registered software installation.",
    )
    is_default = models.BooleanField(
        default=False,
        help_text="Default terminal for this store. This does not automatically select it at POS yet.",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["store__name", "-is_default", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["store", "code"],
                name="uniq_pos_terminal_code_per_store",
            ),
        ]

    def __str__(self):
        return f"{self.store.name} - {self.name} ({self.code})"

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if self.is_default:
                POSTerminal.objects.filter(store=self.store, is_default=True).exclude(pk=self.pk).update(is_default=False)
            super().save(*args, **kwargs)



class Printer(TimeStampedModel):
    """Branch printer profile. Browser printing still requires a local destination."""

    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="printers")
    name = models.CharField("Printer name", max_length=120)
    connection = models.CharField(max_length=12, choices=[
        ("usb", "USB"), ("bluetooth", "Bluetooth"), ("network", "Network"), ("other", "Other"),
    ], default="usb")
    purpose = models.CharField(max_length=12, choices=[
        ("receipt", "POS receipt"), ("kitchen", "Kitchen ticket"), ("kiosk", "Kiosk number"),
    ], default="receipt", help_text="Kitchen and kiosk assignments are for reference until direct printing is enabled.")
    receipt_format = models.CharField("Paper and print width", max_length=8, choices=POSTerminal.FORMATS, default="roll57")
    drawer_pin = models.PositiveSmallIntegerField(
        "Automatic cash drawer", choices=[(2, "Cash sales · Pin 2"), (5, "Cash sales · Pin 5")],
        blank=True, null=True, help_text="Leave off unless your printer and drawer support this connector. "
        "Requires the Windows drawer agent. Cash and split payments with cash only.")
    terminal = models.ForeignKey(POSTerminal, blank=True, null=True, on_delete=models.PROTECT,
                                 related_name="printers", help_text="Leave blank to register without assigning.")
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["store", "name"], name="uniq_branch_printer_name"),
            models.UniqueConstraint(fields=["terminal", "purpose"], name="uniq_terminal_printer_role"),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.drawer_pin and (not self.terminal_id or not self.is_active or
                                self.purpose != "receipt" or not self.receipt_format.startswith("roll")):
            raise ValidationError({"drawer_pin": "Assign an active thermal receipt printer or turn the drawer off."})
        if self.terminal_id and self.terminal.store_id != self.store_id:
            raise ValidationError({"terminal": "Choose a terminal at this branch."})
        if self.terminal_id and not self.is_active:
            raise ValidationError({"terminal": "Unassign the terminal before deactivating this printer."})


class RegulatoryApproval(TimeStampedModel):
    """Taxpayer-, branch- or terminal-scoped regulatory authorization evidence."""

    prepared_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Scope(models.TextChoices):
        TAXPAYER = "taxpayer", "Taxpayer"
        BRANCH = "branch", "Branch"
        TERMINAL = "terminal", "POS terminal"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING = "pending", "Pending verification"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"
        REVOKED = "revoked", "Revoked"

    business_entity = models.ForeignKey(
        BusinessEntity, on_delete=models.PROTECT, related_name="regulatory_approvals",
    )
    scope = models.CharField(max_length=12, choices=Scope.choices, default=Scope.TAXPAYER)
    store = models.ForeignKey(
        Store, null=True, blank=True, on_delete=models.PROTECT, related_name="regulatory_approvals",
    )
    terminal = models.ForeignKey(
        POSTerminal, null=True, blank=True, on_delete=models.PROTECT, related_name="regulatory_approvals",
    )
    approval_type = models.CharField(
        max_length=60,
        help_text="Authorization type/code exactly applicable to this taxpayer and deployment; do not assume a universal type.",
    )
    reference_number = models.CharField(max_length=100, blank=True)
    issued_on = models.DateField(null=True, blank=True)
    valid_from = models.DateField(null=True, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    document_reference = models.CharField(
        max_length=255, blank=True,
        help_text="Internal/private reference to supporting evidence. Do not enter a public file URL.",
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    is_active = models.BooleanField(
        default=False, help_text="Operationally enabled after the approval has been verified.",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="verified_regulatory_approvals",
    )
    verification_notes = models.TextField(blank=True, max_length=1000)

    class Meta:
        ordering = ["business_entity__registered_name", "approval_type", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(scope="taxpayer", store__isnull=True, terminal__isnull=True)
                    | models.Q(scope="branch", store__isnull=False, terminal__isnull=True)
                    | models.Q(scope="terminal", store__isnull=False, terminal__isnull=False)
                ),
                name="reg_approval_scope_shape",
            ),
        ]

    @property
    def days_to_expiry(self):
        """Return the live day difference; None means no expiry date was recorded."""
        if not self.valid_until:
            return None
        from django.utils import timezone
        return (self.valid_until - timezone.localdate()).days

    def clean(self):
        from django.core.exceptions import ValidationError

        errors = {}
        if self.scope == self.Scope.TAXPAYER:
            if self.store_id or self.terminal_id:
                errors["scope"] = "Taxpayer-level approvals must not select a branch or terminal."
        elif self.scope == self.Scope.BRANCH:
            if not self.store_id or self.terminal_id:
                errors["scope"] = "Branch-level approvals require a branch and must not select a terminal."
        elif self.scope == self.Scope.TERMINAL:
            if not self.store_id or not self.terminal_id:
                errors["scope"] = "Terminal-level approvals require both a branch and terminal."
        else:
            errors["scope"] = "Choose a valid approval scope."

        if self.store_id and self.business_entity_id and self.store.business_entity_id != self.business_entity_id:
            errors["store"] = "The selected branch does not belong to this taxpayer."
        if self.terminal_id and self.store_id and self.terminal.store_id != self.store_id:
            errors["terminal"] = "The selected terminal does not belong to the selected branch."
        if self.business_entity_id and not self.business_entity.is_active and self.is_active:
            errors["is_active"] = "An inactive taxpayer cannot have an active regulatory approval."
        if self.store_id and not self.store.is_active and self.is_active:
            errors["is_active"] = "An inactive branch cannot have an active regulatory approval."
        if self.terminal_id and not self.terminal.is_active and self.is_active:
            errors["is_active"] = "An inactive terminal cannot have an active regulatory approval."
        if self.valid_from and self.valid_until and self.valid_until < self.valid_from:
            errors["valid_until"] = "The expiry date cannot be earlier than the effective date."
        if self.status == self.Status.VERIFIED:
            if not self.reference_number.strip():
                errors["reference_number"] = "Enter the authorization reference before verification."
            if not self.document_reference.strip():
                errors["document_reference"] = "Enter the supporting document reference before verification."
            if not self.verified_at or not self.verified_by_id:
                errors["status"] = "Use the approval verification action to mark this record verified."
        if self.is_active and self.status != self.Status.VERIFIED:
            errors["is_active"] = "Only a verified approval can be active."
        if self.status in {self.Status.REJECTED, self.Status.REVOKED} and self.is_active:
            errors["is_active"] = "Rejected or revoked approvals cannot be active."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.get_scope_display()} — {self.approval_type} ({self.reference_number or 'No reference'})"


class POSTerminalLease(TimeStampedModel):
    """Exclusive, time-limited ownership of a POS terminal by one browser session."""

    terminal = models.OneToOneField(
        POSTerminal,
        on_delete=models.CASCADE,
        related_name="active_lease",
    )
    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="pos_terminal_leases",
    )
    session_key = models.CharField(max_length=40)
    token = models.UUIDField(unique=True)
    acquired_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["expires_at", "terminal_id"]

    def __str__(self):
        return f"{self.terminal} - {self.user} (expires {self.expires_at:%Y-%m-%d %H:%M:%S})"



def registration_document_upload_to(instance, filename):
    extension = Path(filename).suffix.lower()
    if instance.business_entity_id:
        target = f"business-entities/{instance.business_entity_id}"
    else:
        target = f"stores/{instance.store_id}"
    return f"{target}/{uuid4().hex}{extension}"


class RegistrationDocument(TimeStampedModel):
    """Private supporting evidence for one taxpayer identity or one branch."""

    business_entity = models.OneToOneField(
        BusinessEntity,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="registration_document",
    )
    store = models.OneToOneField(
        Store,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="registration_document",
    )
    file = models.FileField(
        storage=PrivateRegistrationDocumentStorage(),
        upload_to=registration_document_upload_to,
        max_length=500,
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="uploaded_registration_documents",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(business_entity__isnull=False, store__isnull=True)
                    | models.Q(business_entity__isnull=True, store__isnull=False)
                ),
                name="registration_document_one_owner",
            ),
        ]

    def __str__(self):
        if self.business_entity_id:
            return f"Registration document - {self.business_entity}"
        return f"Branch registration document - {self.store}"


class OwnerOperatingBranch(models.Model):
    """Explicit business POS preference. The assignment must still be valid."""
    business = models.OneToOneField(BusinessEntity, primary_key=True, on_delete=models.CASCADE)
    assignment = models.ForeignKey("accounts.UserStoreAssignment", on_delete=models.CASCADE)
