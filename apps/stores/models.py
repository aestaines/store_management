from django.db import models, transaction

from apps.core.models import TimeStampedModel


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
    code = models.CharField(max_length=20, unique=True)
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
                Store.objects.exclude(pk=self.pk).filter(is_default=True).update(is_default=False)
            super().save(*args, **kwargs)


class Warehouse(TimeStampedModel):
    class Kind(models.TextChoices):
        FLOOR = "floor", "Sales floor / shelf"
        BACKROOM = "backroom", "Back room / stockroom"
        WAREHOUSE = "warehouse", "Warehouse"

    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="warehouses")
    name = models.CharField(max_length=150)
    code = models.CharField(max_length=30, unique=True)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.FLOOR)
    is_default = models.BooleanField(default=False, help_text="Used by the POS for this store.")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["store__name", "-is_default", "name"]
        constraints = [
            models.UniqueConstraint(fields=["store", "name"], name="uniq_warehouse_name_per_store"),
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
