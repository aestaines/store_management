import datetime as dt
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel

from .validators import validate_receipt

DEFAULT_CATEGORIES = ["Rent", "Electricity", "Water", "Internet", "Salaries", "Transportation", "Supplies",
                      "Maintenance", "Miscellaneous"]


class ExpenseCategory(TimeStampedModel):
    business_entity = models.ForeignKey(
        "stores.BusinessEntity", on_delete=models.PROTECT, null=True, blank=True, related_name="expense_categories",
    )
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "expense categories"
        constraints = [
            models.UniqueConstraint(fields=["business_entity", "name"], name="expense_category_business_name"),
        ]

    def clean(self):
        super().clean()
        if self.pk and type(self).objects.filter(pk=self.pk).exclude(business_entity_id=self.business_entity_id).exists():
            raise ValidationError("An expense category cannot change businesses.")

    def __str__(self):
        return self.name


class Expense(TimeStampedModel):
    class PaymentStatus(models.TextChoices):
        PAID = "paid", "Paid"
        RECORDED_ONLY = "recorded_only", "Recorded only"

    store = models.ForeignKey("stores.Store", on_delete=models.PROTECT, related_name="expenses")
    category = models.ForeignKey(ExpenseCategory, on_delete=models.PROTECT, related_name="expenses")
    expense_date = models.DateField(default=dt.date.today)
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    payee = models.CharField(max_length=150, blank=True)
    description = models.CharField(max_length=255, blank=True)
    receipt = models.FileField(upload_to="expenses/%Y/%m/", blank=True, validators=[validate_receipt],
                               help_text="PDF, PNG or JPG, up to 5 MB.")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-expense_date", "-id"]

    def clean(self):
        super().clean()
        if self.category_id and self.store_id and self.category.business_entity_id != self.store.business_entity_id:
            raise ValidationError({"category": "Choose a category from this business."})

    @property
    def can_edit(self):
        return not hasattr(self, "funding_request")

    @property
    def payment_status(self):
        # Only paid requests may link an Expense (enforced by the request's
        # payment-state constraint). Legacy/manual rows cannot establish payment.
        return (self.PaymentStatus.PAID if hasattr(self, "funding_request")
                else self.PaymentStatus.RECORDED_ONLY).label

    @property
    def funding_source(self):
        request = getattr(self, "funding_request", None)
        if not request:
            return "Unlinked"
        if request.fund_entry_id:
            return request.fund_entry.source.name
        if request.drawer_event_id:
            return f"POS · {request.drawer_event.shift.terminal.code}"
        return "Unlinked"

    def __str__(self):
        return f"{self.category} {self.amount} on {self.expense_date}"
