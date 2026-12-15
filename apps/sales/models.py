import uuid
from decimal import Decimal

from .storage import PrivatePaymentProofStorage
from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel

USER = settings.AUTH_USER_MODEL


class Sale(TimeStampedModel):
    class Status(models.TextChoices):
        COMPLETED = "completed", "Completed"
        PARTIAL = "partially_returned", "Partially returned"
        RETURNED = "returned", "Fully returned"

    class PriceType(models.TextChoices):
        RETAIL = "retail", "Retail"
        WHOLESALE = "wholesale", "Wholesale"

    number = models.CharField(max_length=24, unique=True, null=True, blank=True)
    store = models.ForeignKey("stores.Store", on_delete=models.PROTECT, related_name="sales")
    terminal = models.ForeignKey(
        "stores.POSTerminal",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sales",
        help_text="POS terminal that issued this sale. Null for legacy or non-POS sales.",
    )
    warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.PROTECT, related_name="sales")
    cashier = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="sales")
    customer = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.SET_NULL, related_name="sales")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.COMPLETED, db_index=True)
    price_type = models.CharField(max_length=10, choices=PriceType.choices, default=PriceType.RETAIL)
    prices_include_tax = models.BooleanField(
        null=True,
        blank=True,
        help_text="Pricing mode captured when the sale was completed. Null for legacy sales."
    )
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, help_text="Price x quantity before discounts.")
    discount_type = models.CharField(max_length=10, blank=True)
    discount_value = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    discount_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    promotion_discount_total = models.DecimalField(
        max_digits=14, decimal_places=2, default=0
    )
    customer_discount_total = models.DecimalField(
        max_digits=14, decimal_places=2, default=0
    )
    senior_discount_total = models.DecimalField(
        max_digits=14, decimal_places=2, default=0
    )
    pwd_discount_total = models.DecimalField(
        max_digits=14, decimal_places=2, default=0
    )
    bnpc_discount_total = models.DecimalField(
        max_digits=14, decimal_places=2, default=0
    )
    manual_discount_total = models.DecimalField(
        max_digits=14, decimal_places=2, default=0
    )
    tax_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=14, decimal_places=2, help_text="Amount the customer pays.")
    amount_tendered = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    change_given = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    idempotency_key = models.UUIDField(unique=True, default=uuid.uuid4, editable=False)
    loyalty_points_earned = models.PositiveIntegerField(default=0)
    loyalty_points_reversed = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["store", "created_at"]), models.Index(fields=["cashier", "created_at"])]

    def __str__(self):
        return self.number or f"Sale {self.pk}"

    @property
    def can_return(self):
        return self.status != self.Status.RETURNED


class SaleItem(models.Model):
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.PROTECT, related_name="sale_items")
    product_name = models.CharField(max_length=255)
    sku = models.CharField(max_length=40)
    unit = models.CharField(max_length=10)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    base_per_unit = models.DecimalField(max_digits=18, decimal_places=6, default=1,
                                        help_text="Base units in one selling unit.")
    unit_price = models.DecimalField(max_digits=14, decimal_places=2)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, default=0, help_text="Cost per base unit at the time of sale.")
    gross_amount = models.DecimalField(max_digits=14, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    promotion = models.ForeignKey(
        "promotions.Promotion",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sale_items",
    )
    promotion_name = models.CharField(max_length=150, blank=True)

    promotion_discount_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=0
    )
    customer_discount_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=0
    )
    senior_discount_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=0
    )
    pwd_discount_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=0
    )
    bnpc_discount_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=0
    )
    manual_discount_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=0
    )
    net_amount = models.DecimalField(max_digits=14, decimal_places=2, help_text="After discount, before tax.")
    tax_type = models.CharField(max_length=10, null=True, blank=True, help_text="Tax classification captured when the sale was completed.")
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, help_text="Tax rate captured when the sale was completed.")
    tax_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    line_total = models.DecimalField(max_digits=14, decimal_places=2)
    returned_quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    refunded_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    refunded_net = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    refunded_tax = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ["id"]

    @property
    def returnable_quantity(self):
        return self.quantity - self.returned_quantity

    @property
    def base_quantity(self):
        return (self.quantity * self.base_per_unit).quantize(Decimal("0.001"))


class SaleItemAllocation(models.Model):
    """Which batch(es) a sold line was taken from, so returns go back to the right place."""

    item = models.ForeignKey(SaleItem, on_delete=models.CASCADE, related_name="allocations")
    batch = models.ForeignKey("inventory.Batch", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    base_quantity = models.DecimalField(max_digits=14, decimal_places=3)
    returned_base_quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)

    class Meta:
        ordering = ["id"]


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        DEBIT = "debit_card", "Debit card"
        CREDIT = "credit_card", "Credit card"
        BANK = "bank_transfer", "Bank transfer"
        GCASH = "gcash", "GCash"
        MAYA = "maya", "Maya"

    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="payments")
    method = models.CharField(max_length=15, choices=Method.choices, db_index=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2, help_text="Amount applied to the sale.")
    tendered = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True, help_text="Cash handed over.")
    reference = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]



class PaymentProof(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending Verification"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"

    payment = models.ForeignKey(
        Payment,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="proofs",
    )

    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.PROTECT,
        related_name="payment_proofs",
    )

    uploaded_by = models.ForeignKey(
        USER,
        null=True,
        on_delete=models.SET_NULL,
        related_name="uploaded_payment_proofs",
    )

    checkout_key = models.UUIDField(db_index=True)
    payment_key = models.UUIDField()

    image = models.ImageField(
        storage=PrivatePaymentProofStorage(),
        upload_to="%Y/%m/",
    )

    method = models.CharField(
        max_length=15,
        choices=Payment.Method.choices,
    )

    amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
    )

    reference = models.CharField(
        max_length=80,
        blank=True,
    )

    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    
    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["checkout_key", "payment_key"],
                name="uniq_payment_proof_checkout_payment",
            ),
        ]

    def __str__(self):
        return f"Payment proof #{self.pk} - {self.get_status_display()}"

    @property
    def is_pending(self):
        return self.status == self.Status.PENDING
    
class SuspendedSale(TimeStampedModel):
    """A cart put on hold at the POS. Its quantities are reserved until it is resumed or discarded."""

    store = models.ForeignKey("stores.Store", on_delete=models.CASCADE, related_name="held_sales")
    warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.CASCADE, related_name="held_sales")
    cashier = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="held_sales")
    customer = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    label = models.CharField(max_length=80, blank=True)
    price_type = models.CharField(max_length=10, default="retail")
    discount_type = models.CharField(max_length=10, blank=True)
    discount_value = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cart = models.JSONField(default=list)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.label or f"Held sale {self.pk}"


class SaleReturn(TimeStampedModel):
    class RefundMethod(models.TextChoices):
        CASH = "cash", "Cash"
        CARD = "card", "Back to card"
        GCASH = "gcash", "GCash"
        MAYA = "maya", "Maya"
        BANK = "bank_transfer", "Bank transfer"

    number = models.CharField(max_length=24, unique=True, null=True, blank=True)
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="returns")
    reason = models.CharField(max_length=255)
    refund_method = models.CharField(max_length=15, choices=RefundMethod.choices, default=RefundMethod.CASH)
    refund_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    refund_net = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    refund_tax = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    created_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.number or f"Return {self.pk}"


class SaleReturnItem(models.Model):
    class Condition(models.TextChoices):
        RESELLABLE = "resellable", "Good condition (resellable)"
        DAMAGED = "damaged", "Damaged / not resellable"

    sale_return = models.ForeignKey(SaleReturn, on_delete=models.CASCADE, related_name="items")
    sale_item = models.ForeignKey(SaleItem, on_delete=models.PROTECT, related_name="return_items")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    condition = models.CharField(max_length=12, choices=Condition.choices, default=Condition.RESELLABLE)
    restocked_base_quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    refund_amount = models.DecimalField(max_digits=14, decimal_places=2)
    net_amount = models.DecimalField(max_digits=14, decimal_places=2)
    tax_amount = models.DecimalField(max_digits=14, decimal_places=2)


class BNPCWeeklyUsage(models.Model):
    """
    Tracks a customer's BNPC discount usage across all stores.

    The weekly limit is shared across every branch.
    Week starts on Monday and ends on Sunday.
    """

    customer = models.ForeignKey(
        "customers.Customer",
        on_delete=models.PROTECT,
        related_name="bnpc_weekly_usage",
    )

    week_start = models.DateField(
        help_text="Monday of the calendar week.",
    )

    discount_used = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
    )

    qualified_purchase_total = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
        help_text="Total qualified BNPC purchases recorded for this week.",
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-week_start"]
        constraints = [
            models.UniqueConstraint(
                fields=["customer", "week_start"],
                name="unique_customer_bnpc_week",
            ),
        ]
        indexes = [
            models.Index(fields=["customer", "week_start"]),
        ]

    def __str__(self):
        return f"{self.customer.name} - BNPC week {self.week_start}"