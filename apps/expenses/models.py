import datetime as dt
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel

from .validators import validate_receipt

DEFAULT_CATEGORIES = ["Rent", "Electricity", "Water", "Internet", "Salaries", "Transportation", "Supplies",
                      "Maintenance", "Miscellaneous"]


class ExpenseCategory(TimeStampedModel):
    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "expense categories"

    def __str__(self):
        return self.name


class Expense(TimeStampedModel):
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

    def __str__(self):
        return f"{self.category} {self.amount} on {self.expense_date}"
