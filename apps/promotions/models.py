
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel


class Promotion(TimeStampedModel):
    class DiscountType(models.TextChoices):
        PERCENT = "percent", "Percentage"
        AMOUNT = "amount", "Fixed amount"

    business_entity = models.ForeignKey(
        "stores.BusinessEntity", null=True, blank=True, on_delete=models.PROTECT,
        related_name="promotions",
    )
    name = models.CharField(max_length=150)
    description = models.CharField(max_length=255, blank=True)

    products = models.ManyToManyField(
        "catalog.Product",
        related_name="promotions",
        help_text="Products covered by this promotion.",
    )

    stores = models.ManyToManyField(
        "stores.Store",
        blank=True,
        related_name="promotions",
        help_text="Leave empty to apply this promotion to all stores.",
    )

    discount_type = models.CharField(
        max_length=10,
        choices=DiscountType.choices,
    )

    discount_value = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
        help_text="Enter a percentage or fixed amount.",
    )

    starts_on = models.DateField()
    ends_on = models.DateField()

    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-starts_on", "name"]
        indexes = [
            models.Index(fields=["is_active", "starts_on", "ends_on"]),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()

        errors = {}

        if self.starts_on and self.ends_on:
            if self.ends_on < self.starts_on:
                errors["ends_on"] = "End date cannot be earlier than start date."

        if self.discount_value is not None:
            if self.discount_value <= 0:
                errors["discount_value"] = "Discount must be greater than zero."

            if (
                self.discount_type == self.DiscountType.PERCENT
                and self.discount_value > 100
            ):
                errors["discount_value"] = "Percentage discount cannot exceed 100%."

        if errors:
            raise ValidationError(errors)

    @property
    def is_global(self):
        return not self.stores.exists()

    
    @property
    def display_status(self):
        from datetime import timedelta
        from django.utils import timezone

        if not self.is_active:
            return "inactive"

        today = timezone.localdate()

        if today < self.starts_on:
            return "scheduled"

        if today > self.ends_on:
            return "expired"

        if self.ends_on <= today + timedelta(days=7):
            return "expiring_soon"

        return "active"
    
    @property
    def store_scope_label(self):
        return "All stores" if self.is_global else f"{self.stores.count()} selected stores"
