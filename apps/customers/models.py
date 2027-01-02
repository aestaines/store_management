from uuid import uuid4


from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel


class Customer(TimeStampedModel):

    class StatutoryDiscountType(models.TextChoices):
        NONE = "", "No statutory discount"
        SENIOR = "senior", "Senior Citizen"
        PWD = "pwd", "Person with Disability (PWD)"

    business_entity = models.ForeignKey(
        "stores.BusinessEntity", null=True, blank=True, on_delete=models.PROTECT,
        related_name="customers",
    )
    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=255, blank=True)

    discount_percent = models.DecimalField(
        "Standing discount (%)",
        max_digits=5,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Applied automatically at the POS when this customer is chosen.",
    )

    statutory_discount_type = models.CharField(
        "Statutory discount type",
        max_length=10,
        choices=StatutoryDiscountType.choices,
        blank=True,
        default="",
        help_text="Select Senior Citizen or PWD only after verifying the customer's eligibility.",
    )

    statutory_id_last4 = models.CharField(
        "Last 4 characters of statutory ID",
        max_length=4,
        blank=True,
        help_text="Optional reference only. Do not store the complete government ID number here.",
    )

    statutory_id_verified = models.BooleanField(
        "Statutory ID verified",
        default=False,
        help_text="Staff must verify the customer's valid ID before applying statutory discounts.",
    )

    bnpc_id_verified = models.BooleanField(
        "BNPC ID verified",
        default=False,
        help_text="Staff has verified the customer's valid BNPC eligibility ID.",
    )

    bnpc_booklet_verified = models.BooleanField(
        "BNPC purchase booklet verified",
        default=False,
        help_text="Staff has verified the customer's BNPC purchase booklet.",
    )
    
    loyalty_points = models.PositiveIntegerField(default=0)
    notes = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class CustomerPortalProfile(TimeStampedModel):
    """External buyer identity; never a tenant employment or administration grant."""
    user = models.OneToOneField("accounts.User", on_delete=models.PROTECT, related_name="customer_portal_profile")
    portal_only = models.BooleanField(default=False, editable=False)


class CustomerConnectionSettings(TimeStampedModel):
    """Explicit, revocable invitation to apply to one business."""
    business = models.OneToOneField("stores.BusinessEntity", on_delete=models.PROTECT, related_name="customer_connections")
    code = models.UUIDField(default=uuid4, unique=True, editable=False)
    accepting = models.BooleanField(default=False)


class CustomerRelationship(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        SUSPENDED = "suspended", "Suspended"

    profile = models.ForeignKey(CustomerPortalProfile, on_delete=models.PROTECT, related_name="relationships")
    business = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT, related_name="customer_relationships")
    customer = models.OneToOneField(Customer, on_delete=models.PROTECT, null=True, blank=True, related_name="portal_relationship")
    requested_name = models.CharField(max_length=150)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey("accounts.User", null=True, on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["profile", "business"], name="customer_portal_business_unique"),
            models.CheckConstraint(condition=(
                models.Q(status="pending", customer__isnull=True, reviewed_by__isnull=True, reviewed_at__isnull=True) |
                models.Q(status="rejected", customer__isnull=True, reviewed_by__isnull=False, reviewed_at__isnull=False) |
                models.Q(status__in=["approved", "suspended"], customer__isnull=False,
                         reviewed_by__isnull=False, reviewed_at__isnull=False)
            ), name="customer_portal_review_state"),
        ]


class CustomerCreditPolicy(TimeStampedModel):
    """Business-owned credit configuration for an existing customer record."""
    class Classification(models.TextChoices):
        INDIVIDUAL = "individual", "Individual"
        RESELLER = "reseller", "Reseller"
        BUSINESS = "business", "Business"
        DISTRIBUTOR = "distributor", "Distributor"

    customer = models.OneToOneField(Customer, on_delete=models.PROTECT, related_name="credit_policy")
    classification = models.CharField(max_length=12, choices=Classification.choices, default=Classification.INDIVIDUAL)
    credit_enabled = models.BooleanField(default=False)
    credit_limit = models.DecimalField(max_digits=14, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    payment_terms_days = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(365)])
    block_overdue = models.BooleanField(default=True)
    currency_symbol = models.CharField(max_length=5, editable=False)
    updated_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(credit_limit__gte=0, payment_terms_days__lte=365),
                                   name="customer_credit_valid_amount_terms"),
            models.CheckConstraint(condition=models.Q(credit_enabled=False) |
                                   models.Q(credit_limit__gt=0, payment_terms_days__gte=1),
                                   name="customer_credit_enabled_requirements"),
            models.CheckConstraint(condition=models.Q(classification__in=["individual", "reseller", "business", "distributor"]),
                                   name="customer_credit_classification_valid"),
        ]

    def clean(self):
        super().clean()
        from django.core.exceptions import ValidationError
        if self.credit_enabled and (not self.credit_limit or self.credit_limit <= 0 or not self.payment_terms_days):
            raise ValidationError("Enabled credit requires a positive limit and payment terms from 1 to 365 days.")


class CustomerStorefront(TimeStampedModel):
    """Explicit buyer-facing business listing; never publish tenant records by default."""
    business = models.OneToOneField("stores.BusinessEntity", on_delete=models.PROTECT,
                                    related_name="customer_storefront")
    branch = models.ForeignKey("stores.Store", on_delete=models.PROTECT, related_name="+")
    display_name = models.CharField(max_length=150)
    description = models.CharField(max_length=500, blank=True)
    published = models.BooleanField(default=False)
    accept_requests = models.BooleanField(default=False)
    branding_key = models.CharField(max_length=150, blank=True, editable=False)
    accept_credit_applications = models.BooleanField(default=False)
    credit_offer = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["display_name", "pk"]


class CustomerCatalogListing(TimeStampedModel):
    """Owner-reviewed publication of an individual sellable variant."""
    class PriceMode(models.TextChoices):
        QUOTE = "quote", "Price on request"
        RETAIL = "retail", "Retail price"
        TRADE = "trade", "Approved trade price"
        BOTH = "both", "Retail and approved trade prices"

    storefront = models.ForeignKey(CustomerStorefront, on_delete=models.CASCADE, related_name="listings")
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.CASCADE, related_name="+")
    published = models.BooleanField(default=False)
    price_mode = models.CharField(max_length=8, choices=PriceMode.choices, default=PriceMode.QUOTE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["storefront", "variant"], name="customer_catalog_variant_unique"),
            models.CheckConstraint(condition=models.Q(price_mode__in=["quote", "retail", "trade", "both"]),
                                   name="customer_catalog_price_mode_valid"),
        ]


class CreditApplication(TimeStampedModel):
    """Documented request for a seller-specific credit policy, never a receivable."""
    class Status(models.TextChoices):
        PENDING = "pending", "Under review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Declined"

    storefront = models.ForeignKey(CustomerStorefront, on_delete=models.PROTECT)
    buyer = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    currency = models.CharField(max_length=5)
    name = models.CharField(max_length=150)
    requested_limit = models.DecimalField(max_digits=14, decimal_places=2)
    requested_terms = models.PositiveSmallIntegerField()
    purpose = models.CharField(max_length=500)
    document_key = models.CharField(max_length=150, editable=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey("accounts.User", null=True, on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField(null=True)
    review_note = models.CharField(max_length=500, blank=True)
    customer = models.ForeignKey(Customer, null=True, on_delete=models.PROTECT)
    approved_limit = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    approved_terms = models.PositiveSmallIntegerField(null=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.CheckConstraint(condition=models.Q(requested_limit__gt=0, requested_terms__gte=1,
                requested_terms__lte=365), name="customer_credit_request_terms"),
            models.CheckConstraint(condition=(
                models.Q(status="pending", reviewed_by__isnull=True, reviewed_at__isnull=True, customer__isnull=True,
                         approved_limit__isnull=True, approved_terms__isnull=True) |
                models.Q(status="rejected", reviewed_by__isnull=False, reviewed_at__isnull=False, customer__isnull=True,
                         approved_limit__isnull=True, approved_terms__isnull=True) |
                models.Q(status="approved", reviewed_by__isnull=False, reviewed_at__isnull=False, customer__isnull=False,
                         approved_limit__isnull=False, approved_terms__isnull=False, approved_limit__gt=0, approved_terms__gte=1, approved_terms__lte=365)
            ), name="customer_credit_request_state"),
        ]
