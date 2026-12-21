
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
