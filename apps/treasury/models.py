"""Branch-controlled treasury journal; the ledger, not sales, defines fund balances."""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q, Sum

from apps.core.models import TimeStampedModel


class FundAccount(TimeStampedModel):
    class Kind(models.TextChoices):
        CASH = "cash", "Cash safe"
        PETTY = "petty", "Petty cash"
        BANK = "bank", "Bank"
        WALLET = "wallet", "Digital wallet"

    store = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [models.UniqueConstraint(fields=["store", "name"], name="fund_name_branch")]

    @property
    def balance(self):
        return (self.credits.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")) - (
            self.debits.aggregate(total=Sum("amount"))["total"] or Decimal("0.00"))

    def __str__(self):
        return self.name


class FundEntry(TimeStampedModel):
    class Kind(models.TextChoices):
        OPENING = "opening", "Opening balance"
        CAPITAL = "capital", "Owner contribution"
        LOAN = "loan", "Loan proceeds"
        EXTERNAL = "external", "Verified external receipts"
        TRANSFER = "transfer", "Internal transfer"
        EXPENSE = "expense", "Expense payment"
        SUPPLIER_PAYMENT = "supplier_pay", "Supplier payment"
        CUSTOMER_RECEIPT = "customer_rc", "Customer collection"
        COLLECTION = "collection", "Verified POS collection"
        DEPOSIT = "deposit", "Matched POS deposit"

    key = models.UUIDField(unique=True, editable=False)
    store = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    source = models.ForeignKey(FundAccount, null=True, blank=True, related_name="debits", on_delete=models.PROTECT)
    destination = models.ForeignKey(FundAccount, null=True, blank=True, related_name="credits", on_delete=models.PROTECT)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    reference = models.CharField(max_length=160)
    note = models.CharField(max_length=255, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    collection = models.OneToOneField("sales.CashCollection", null=True, blank=True,
                                      related_name="treasury_entry", on_delete=models.PROTECT)
    deposit = models.OneToOneField("sales.CashDeposit", null=True, blank=True,
                                   related_name="treasury_entry", on_delete=models.PROTECT)

    class Meta:
        ordering = ["-pk"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="fund_amount_positive"),
            models.CheckConstraint(condition=(
                Q(kind="transfer", source__isnull=False, destination__isnull=False) |
                Q(kind__in=["expense", "supplier_pay"], source__isnull=False, destination__isnull=True) |
                Q(kind__in=["opening", "capital", "loan", "external", "collection", "deposit", "customer_rc"],
                  source__isnull=True, destination__isnull=False)
            ), name="fund_entry_direction"),
            models.CheckConstraint(condition=~Q(source=models.F("destination")), name="fund_distinct_accounts"),
            models.CheckConstraint(condition=(
                Q(kind="collection", collection__isnull=False, deposit__isnull=True) |
                Q(kind="deposit", collection__isnull=True, deposit__isnull=False) |
                (~Q(kind__in=["collection", "deposit"]) & Q(collection__isnull=True, deposit__isnull=True))
            ), name="fund_entry_external_source"),
        ]


class FundReconciliation(TimeStampedModel):
    account = models.ForeignKey(FundAccount, on_delete=models.PROTECT, related_name="reconciliations")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    expected = models.DecimalField(max_digits=14, decimal_places=2)
    actual = models.DecimalField(max_digits=14, decimal_places=2)
    reference = models.CharField(max_length=160)
    note = models.CharField(max_length=255, blank=True)

    @property
    def difference(self):
        return self.actual - self.expected


class ExpenseRequest(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        PAID = "paid", "Paid"

    key = models.UUIDField(unique=True, editable=False)
    store = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    category = models.ForeignKey("expenses.ExpenseCategory", on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    payee = models.CharField(max_length=150)
    description = models.CharField(max_length=255)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField(null=True)
    review_note = models.CharField(max_length=255, blank=True)
    owner_self_approved = models.BooleanField(default=False, editable=False)
    drawer_allowed = models.BooleanField(default=False)
    expense = models.OneToOneField("expenses.Expense", null=True, on_delete=models.PROTECT, related_name="funding_request")
    fund_entry = models.OneToOneField(FundEntry, null=True, on_delete=models.PROTECT)
    drawer_event = models.OneToOneField("sales.ShiftEvent", null=True, on_delete=models.PROTECT)
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    paid_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-pk"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="treasury_expense_positive"),
            # The owner exception is recorded at decision time, not recalculated after ownership transfer.
            models.CheckConstraint(condition=(
                (Q(owner_self_approved=False) & ~Q(requested_by=models.F("reviewed_by"))) |
                Q(owner_self_approved=True, requested_by=models.F("reviewed_by"), status__in=["approved", "paid"],
                  reviewed_by__isnull=False)
            ), name="treasury_expense_review_policy"),
            models.CheckConstraint(condition=(
                Q(status="pending", reviewed_by__isnull=True, reviewed_at__isnull=True) |
                Q(status__in=["approved", "rejected", "paid"], reviewed_by__isnull=False, reviewed_at__isnull=False)
            ), name="treasury_expense_review_state"),
            models.CheckConstraint(condition=(
                Q(status="paid", expense__isnull=False, paid_by__isnull=False, paid_at__isnull=False) &
                (Q(fund_entry__isnull=False, drawer_event__isnull=True) |
                 Q(fund_entry__isnull=True, drawer_event__isnull=False)) |
                (~Q(status="paid") & Q(expense__isnull=True, paid_by__isnull=True, paid_at__isnull=True,
                                      fund_entry__isnull=True, drawer_event__isnull=True))
            ), name="treasury_expense_payment_state"),
        ]
