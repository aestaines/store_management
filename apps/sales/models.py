import uuid
from decimal import Decimal

from .storage import PrivatePaymentProofStorage
from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel

USER = settings.AUTH_USER_MODEL


class ShiftPolicy(models.Model):
    business = models.OneToOneField("stores.BusinessEntity", on_delete=models.PROTECT)
    enabled = models.BooleanField(default=False)


class TerminalReading(models.Model):
    """Saved terminal report. Only a Z closes a group of shifts."""
    terminal = models.ForeignKey("stores.POSTerminal", on_delete=models.PROTECT)
    store = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    business = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    operator = models.ForeignKey(USER, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    kind = models.CharField(max_length=1)
    sequence = models.PositiveIntegerField()
    snapshot = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["terminal", "kind", "sequence"], name="terminal_reading_seq")]


class CashierShift(models.Model):
    z_reading = models.ForeignKey(TerminalReading, on_delete=models.PROTECT, null=True, related_name="shifts")
    store = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    terminal = models.ForeignKey("stores.POSTerminal", on_delete=models.PROTECT)
    cashier = models.ForeignKey(USER, on_delete=models.PROTECT)
    opened_at = models.DateTimeField(auto_now_add=True)
    opening = models.DecimalField(max_digits=14, decimal_places=2)
    # MySQL permits multiple NULLs in a unique index. Closed shifts use NULL.
    active = models.BooleanField(null=True, default=True)
    closed_at = models.DateTimeField(null=True)
    closed_by = models.ForeignKey(USER, null=True, on_delete=models.PROTECT, related_name="+")
    counted = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    summary = models.JSONField(default=dict)
    # NULL on historical shifts means the physical disposition was never recorded.
    previous = models.OneToOneField("self", null=True, related_name="successor", on_delete=models.PROTECT)
    received = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    retained = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    recipient = models.CharField(max_length=120, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["terminal", "active"], name="one_live_shift_per_terminal")]


class ShiftEvent(models.Model):
    shift = models.ForeignKey(CashierShift, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(USER, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    operation = models.CharField(max_length=16)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    note = models.CharField(max_length=240, blank=True)
    key = models.UUIDField(unique=True)


class Sale(TimeStampedModel):
    dining = models.CharField(max_length=10, blank=True, default="", choices=[("here", "Dine-in"), ("away", "Takeout")])
    shift = models.ForeignKey(CashierShift, on_delete=models.PROTECT, null=True, blank=True)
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
        return self.status != self.Status.RETURNED and not hasattr(self, 'credit_receivable')

    @property
    def payment_arrangement(self):
        return 'Credit at checkout' if hasattr(self, 'credit_receivable') else 'Standard sale'



class InvoiceSeries(TimeStampedModel):
    """Controlled numeric invoice range assigned to an authorized taxpayer scope."""

    class Scope(models.TextChoices):
        TAXPAYER = "taxpayer", "Taxpayer"
        BRANCH = "branch", "Branch"
        TERMINAL = "terminal", "POS terminal"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ACTIVE = "active", "Active"
        EXHAUSTED = "exhausted", "Exhausted"
        SUSPENDED = "suspended", "Suspended"
        CLOSED = "closed", "Closed"

    business_entity = models.ForeignKey(
        "stores.BusinessEntity", on_delete=models.PROTECT, related_name="invoice_series",
    )
    scope = models.CharField(max_length=12, choices=Scope.choices, default=Scope.TAXPAYER)
    store = models.ForeignKey(
        "stores.Store", null=True, blank=True, on_delete=models.PROTECT, related_name="invoice_series",
    )
    terminal = models.ForeignKey(
        "stores.POSTerminal", null=True, blank=True, on_delete=models.PROTECT, related_name="invoice_series",
    )
    regulatory_approval = models.ForeignKey(
        "stores.RegulatoryApproval", on_delete=models.PROTECT, related_name="invoice_series",
    )
    document_type = models.CharField(
        max_length=50,
        help_text="Document type/code supported by the taxpayer's actual authorization.",
    )
    prefix = models.CharField(max_length=40, blank=True)
    suffix = models.CharField(max_length=40, blank=True)
    number_start = models.PositiveBigIntegerField()
    number_end = models.PositiveBigIntegerField()
    next_number = models.PositiveBigIntegerField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    effective_from = models.DateField(null=True, blank=True)
    effective_until = models.DateField(null=True, blank=True)
    replaces_series = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="replacement_series",
    )
    warning_threshold_1 = models.PositiveSmallIntegerField(default=70)
    warning_threshold_2 = models.PositiveSmallIntegerField(default=85)
    warning_threshold_3 = models.PositiveSmallIntegerField(default=95)
    activated_at = models.DateTimeField(null=True, blank=True)
    activated_by = models.ForeignKey(
        USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="activated_invoice_series",
    )
    notes = models.TextField(blank=True, max_length=1000)

    class Meta:
        ordering = ["business_entity__registered_name", "document_type", "number_start"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(scope="taxpayer", store__isnull=True, terminal__isnull=True)
                    | models.Q(scope="branch", store__isnull=False, terminal__isnull=True)
                    | models.Q(scope="terminal", store__isnull=False, terminal__isnull=False)
                ),
                name="invoice_series_scope_shape",
            ),
            models.CheckConstraint(
                condition=models.Q(number_start__lte=models.F("number_end")),
                name="invoice_series_valid_range",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(next_number__gte=models.F("number_start"))
                    & models.Q(next_number__lte=models.F("number_end") + 1)
                ),
                name="invoice_series_cursor_range",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(warning_threshold_1__gt=0)
                    & models.Q(warning_threshold_1__lt=models.F("warning_threshold_2"))
                    & models.Q(warning_threshold_2__lt=models.F("warning_threshold_3"))
                    & models.Q(warning_threshold_3__lt=100)
                ),
                name="invoice_series_warning_order",
            ),
        ]

    @property
    def numbers_left(self):
        return max(0, self.number_end - self.next_number + 1)

    @staticmethod
    def _scopes_overlap(left, right):
        if left.scope == InvoiceSeries.Scope.TAXPAYER or right.scope == InvoiceSeries.Scope.TAXPAYER:
            return True
        if left.scope == InvoiceSeries.Scope.BRANCH and right.scope == InvoiceSeries.Scope.BRANCH:
            return left.store_id == right.store_id
        if left.scope == InvoiceSeries.Scope.BRANCH:
            return left.store_id == right.store_id
        if right.scope == InvoiceSeries.Scope.BRANCH:
            return left.store_id == right.store_id
        return left.terminal_id == right.terminal_id

    def clean(self):
        from django.core.exceptions import ValidationError
        from django.utils import timezone

        errors = {}
        if self.scope == self.Scope.TAXPAYER:
            if self.store_id or self.terminal_id:
                errors["scope"] = "Taxpayer-level series must not select a branch or terminal."
        elif self.scope == self.Scope.BRANCH:
            if not self.store_id or self.terminal_id:
                errors["scope"] = "Branch-level series require a branch and must not select a terminal."
        elif self.scope == self.Scope.TERMINAL:
            if not self.store_id or not self.terminal_id:
                errors["scope"] = "Terminal-level series require both a branch and terminal."
        else:
            errors["scope"] = "Choose a valid invoice-series scope."

        if self.store_id and self.business_entity_id and self.store.business_entity_id != self.business_entity_id:
            errors["store"] = "The selected branch does not belong to this taxpayer."
        if self.terminal_id and self.store_id and self.terminal.store_id != self.store_id:
            errors["terminal"] = "The selected terminal does not belong to the selected branch."
        if self.number_start is not None and self.number_end is not None and self.number_start > self.number_end:
            errors["number_end"] = "The ending number must not be lower than the starting number."
        if self.number_start is not None and self.number_end is not None and self.next_number is not None:
            if not self.number_start <= self.next_number <= self.number_end + 1:
                errors["next_number"] = "The next number must be within the authorized range or one past its end."
        if self.status == self.Status.ACTIVE and self.next_number is not None and self.number_end is not None and self.next_number > self.number_end:
            errors["status"] = "An exhausted range cannot be activated."
        if self.status == self.Status.ACTIVE and self.business_entity_id and not self.business_entity.is_active:
            errors["business_entity"] = "An inactive taxpayer cannot issue invoices."
        if self.status == self.Status.ACTIVE and self.store_id and not self.store.is_active:
            errors["store"] = "An inactive branch cannot issue invoices."
        if self.status == self.Status.ACTIVE and self.terminal_id and not self.terminal.is_active:
            errors["terminal"] = "An inactive terminal cannot issue invoices."
        if self.status == self.Status.EXHAUSTED and self.next_number is not None and self.number_end is not None and self.next_number != self.number_end + 1:
            errors["status"] = "An exhausted series must have advanced exactly past its authorized ending number."
        if self.effective_from and self.effective_until and self.effective_until < self.effective_from:
            errors["effective_until"] = "The end date cannot be earlier than the start date."
        thresholds = (self.warning_threshold_1, self.warning_threshold_2, self.warning_threshold_3)
        if not (0 < thresholds[0] < thresholds[1] < thresholds[2] < 100):
            errors["warning_threshold_3"] = "Warning thresholds must be ascending percentages below 100."

        approval = self.regulatory_approval if self.regulatory_approval_id else None
        if self.status == self.Status.ACTIVE and approval is None:
            errors["regulatory_approval"] = "An active invoice series must be linked to a regulatory approval."
        if approval:
            if approval.business_entity_id != self.business_entity_id:
                errors["regulatory_approval"] = "The approval belongs to a different taxpayer."
            approval_covers = (
                approval.scope == "taxpayer"
                or (
                    approval.scope == "branch"
                    and self.store_id == approval.store_id
                    and self.scope in {self.Scope.BRANCH, self.Scope.TERMINAL}
                )
                or (
                    approval.scope == "terminal"
                    and self.scope == self.Scope.TERMINAL
                    and self.terminal_id == approval.terminal_id
                )
            )
            if not approval_covers:
                errors["regulatory_approval"] = "The selected approval does not cover this invoice-series scope."
            if self.status == self.Status.ACTIVE:
                today = timezone.localdate()
                if approval.status != "verified" or not approval.is_active:
                    errors["regulatory_approval"] = "Only a verified and active approval can support an active series."
                if approval.valid_from and approval.valid_from > today:
                    errors["regulatory_approval"] = "The linked approval is not yet effective."
                if approval.valid_until and approval.valid_until < today:
                    errors["regulatory_approval"] = "The linked approval has expired."

        if self.replaces_series_id:
            if self.replaces_series_id == self.pk:
                errors["replaces_series"] = "A series cannot replace itself."
            elif (
                self.replaces_series.business_entity_id != self.business_entity_id
                or self.replaces_series.document_type != self.document_type
            ):
                errors["replaces_series"] = "A replacement series must belong to the same taxpayer and document type."

        if self.status == self.Status.ACTIVE:
            if not self.activated_at or not self.activated_by_id:
                errors["status"] = "Use the controlled activation action to activate an invoice series."
            if self.business_entity_id and self.document_type and self.number_start is not None and self.number_end is not None:
                candidates = type(self).objects.filter(
                    business_entity_id=self.business_entity_id,
                    document_type=self.document_type,
                    status=self.Status.ACTIVE,
                    number_start__lte=self.number_end,
                    number_end__gte=self.number_start,
                ).exclude(pk=self.pk)
                for other in candidates.select_related("store", "terminal"):
                    if self._scopes_overlap(self, other):
                        errors["number_start"] = (
                            "This range overlaps another active series whose authorized operating scope intersects this one."
                        )
                        break

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.business_entity} — {self.document_type} {self.prefix}{self.number_start}-{self.number_end}{self.suffix}"


class SaleItem(models.Model):
    needs_preparation = models.BooleanField(default=False)
    prepared_at = models.DateTimeField(null=True)
    prepared_by = models.ForeignKey(USER, null=True, on_delete=models.PROTECT, related_name="prepared_items")

    @property
    def order_label(self):
        return f"{self.product_name} · {self.customization}" if self.customization else self.product_name

    customization = models.TextField(blank=True, default="", editable=False)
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
    shift = models.ForeignKey(CashierShift, null=True, blank=True, on_delete=models.PROTECT, related_name="held_sales")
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

    @property
    def payout_status(self):
        payout = getattr(self, "cash_payout", None)
        if not payout:
            return "—"
        return "Paid from drawer" if payout.event_id else "Awaiting cash payout"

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


class CashRefund(models.Model):
    """A posted cash return is payable once, independently of its original sale shift."""
    returned = models.OneToOneField(SaleReturn, related_name="cash_payout", on_delete=models.PROTECT)
    store = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    event = models.OneToOneField(ShiftEvent, null=True, on_delete=models.PROTECT)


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


class SaleInvoice(models.Model):
    """Permanent allocation. Reprints read the captured number even after series closure."""

    sale = models.OneToOneField(Sale, on_delete=models.PROTECT, related_name="invoice")
    series = models.ForeignKey(InvoiceSeries, on_delete=models.PROTECT, related_name="allocations")
    business_entity = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    sequence = models.PositiveBigIntegerField()
    number = models.CharField(max_length=100)
    issued_at = models.DateTimeField(auto_now_add=True)

    @property
    def receipt_number(self):
        """Pad only the sequence, preserving the captured identifier if the series changed."""
        prefix, suffix = self.series.prefix, self.series.suffix
        if self.number != f"{prefix}{self.sequence}{suffix}":
            return self.number
        return f"{prefix}{self.sequence:08d}{suffix}"

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["series", "sequence"], name="uniq_invoice_series_sequence"),
            models.UniqueConstraint(fields=["business_entity", "number"], name="uniq_invoice_business_number"),
        ]


class ReturnRequest(models.Model):
    """Immutable proposed lines. A decision can create at most one posted return."""
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="return_requests")
    requester = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    submitted = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=255)
    method = models.CharField(max_length=15)
    lines = models.JSONField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    reviewer = models.ForeignKey(USER, null=True, on_delete=models.PROTECT, related_name="+")
    decided = models.DateTimeField(null=True)
    rejection = models.CharField(max_length=255, blank=True)
    result = models.OneToOneField(SaleReturn, null=True, on_delete=models.PROTECT, related_name="proposal")


class CashCollection(models.Model):
    """The shift is the source of the cash, including retained cash after close."""
    shift = models.ForeignKey(CashierShift, on_delete=models.PROTECT, related_name="collections")
    pickup = models.OneToOneField("DrawerPickup", null=True, on_delete=models.PROTECT)
    close_slot = models.BooleanField(null=True, default=True)
    business = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    recipient = models.ForeignKey(USER, on_delete=models.PROTECT)
    expected = models.DecimalField(max_digits=14, decimal_places=2)
    received = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    acknowledged_at = models.DateTimeField(null=True)
    note = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["shift", "close_slot"], name="single_closing_collection"),
            models.CheckConstraint(condition=(
                models.Q(pickup__isnull=True, close_slot__isnull=False, close_slot=True) |
                models.Q(pickup__isnull=False, close_slot__isnull=True)), name="collection_source_slot"),
            models.CheckConstraint(condition=models.Q(expected__gt=0), name="positive_collection"),
            models.CheckConstraint(
                condition=(models.Q(received__isnull=True, acknowledged_at__isnull=True) |
                           models.Q(received__isnull=False, received__gte=0, acknowledged_at__isnull=False)),
                name="collection_count_state"),
        ]
        indexes = [models.Index(fields=["business", "recipient", "acknowledged_at"], name="collection_inbox_idx")]

    @property
    def difference(self):
        return None if self.received is None else self.received - self.expected


class CollectionReview(models.Model):
    """One investigation submission. A returned submission stays in the history."""
    class Outcome(models.TextChoices):
        RECONCILED = "reconciled", "Recount reconciled"
        VARIANCE = "variance", "Confirmed variance"

    collection = models.ForeignKey(CashCollection, related_name="reviews", on_delete=models.PROTECT)
    investigator = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    submitted_at = models.DateTimeField(auto_now_add=True)
    recount = models.DecimalField(max_digits=14, decimal_places=2)
    findings = models.CharField(max_length=1000)
    reviewer = models.ForeignKey(USER, null=True, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(null=True)
    approved = models.BooleanField(null=True)
    reason = models.CharField(max_length=1000, blank=True)

    @property
    def outcome(self):
        return self.Outcome.RECONCILED if self.recount == self.collection.expected else self.Outcome.VARIANCE

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(recount__gte=0), name="collection_recount_nonnegative"),
            models.CheckConstraint(condition=~models.Q(investigator=models.F("reviewer")),
                                   name="collection_distinct_reviewer"),
            models.CheckConstraint(
                condition=(models.Q(approved__isnull=True, reviewer__isnull=True, decided_at__isnull=True) |
                           models.Q(approved__isnull=False, reviewer__isnull=False, decided_at__isnull=False)),
                name="collection_decision_complete"),
        ]


class CashDeposit(models.Model):
    bank_account = models.ForeignKey("treasury.FundAccount", null=True, blank=True,
                                     on_delete=models.PROTECT, related_name="pos_deposits")
    business = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    store = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    recorded_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    deposited_on = models.DateField()
    account = models.CharField(max_length=80)
    reference = models.CharField(max_length=80)
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    voided_at = models.DateTimeField(null=True)
    voided_by = models.ForeignKey(USER, null=True, on_delete=models.PROTECT, related_name="+")
    void_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["business", "account", "reference"], name="unique_cash_deposit_slip"),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="deposit_positive_amount"),
        ]


class DepositAllocation(models.Model):
    deposit = models.ForeignKey(CashDeposit, on_delete=models.PROTECT, related_name="allocations")
    collection = models.ForeignKey(CashCollection, on_delete=models.PROTECT, related_name="allocations")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    # Voids retain historical lines. NULL releases the unique slot on MariaDB.
    active = models.BooleanField(default=True, null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["collection", "active"], name="one_active_deposit_per_collection"),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="deposit_line_positive"),
        ]


class StatementCheck(models.Model):
    """A comparison to the full bank credit, never an incremental cash movement."""
    deposit = models.ForeignKey(CashDeposit, on_delete=models.PROTECT, related_name="checks")
    checked_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    checked_at = models.DateTimeField(auto_now_add=True)
    posted_on = models.DateField()
    reference = models.CharField(max_length=80)
    credited = models.DecimalField(max_digits=16, decimal_places=2)
    note = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(credited__gte=0), name="statement_credit_nonnegative"),
        ]

    @property
    def difference(self):
        return self.credited - self.deposit.amount


class DrawerPickup(models.Model):
    """Terminal custody ledger. A request reserves the drawer only after acceptance."""
    terminal = models.ForeignKey("stores.POSTerminal", on_delete=models.PROTECT)
    source = models.ForeignKey(CashierShift, on_delete=models.PROTECT)
    collector = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    standalone = models.BooleanField()
    cashier_request = models.UUIDField(null=True, unique=True)
    collector_ready_at = models.DateTimeField(null=True)

    @property
    def waiting_for_collector(self):
        return self.cashier_request is not None and self.collector_ready_at is None

    active = models.BooleanField(null=True, default=True)
    started_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True)
    completed_at = models.DateTimeField(null=True)
    cancelled_at = models.DateTimeField(null=True)
    cancelled_by = models.ForeignKey(USER, null=True, on_delete=models.PROTECT, related_name="+")
    expected = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    counted = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    remaining = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    note = models.CharField(max_length=240, blank=True)
    z_reading = models.ForeignKey(TerminalReading, null=True, on_delete=models.PROTECT, related_name="pickups")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["terminal", "active"], name="one_live_drawer_pickup")]


class DrawerLimit(models.Model):
    """Optional advisory thresholds in the terminal's branch currency."""
    business = models.ForeignKey("stores.BusinessEntity", on_delete=models.CASCADE)
    terminal = models.ForeignKey("stores.POSTerminal", on_delete=models.CASCADE)
    enabled = models.BooleanField(default=True)
    notify = models.DecimalField(max_digits=14, decimal_places=2)
    collect = models.DecimalField(max_digits=14, decimal_places=2)
    urgent = models.DecimalField(max_digits=14, decimal_places=2)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["business", "terminal"], name="branch_drawer_limit"),
            models.CheckConstraint(condition=models.Q(notify__gt=0, collect__gt=models.F("notify"),
                                                       urgent__gt=models.F("collect")), name="ordered_drawer_limits"),
        ]


class KitchenTicket(models.Model):
    sale = models.OneToOneField(Sale, on_delete=models.PROTECT, related_name="kitchen_ticket")
    version = models.PositiveIntegerField(default=1)
    claimed_at = models.DateTimeField(null=True, db_index=True)
    claimed_by = models.ForeignKey(USER, null=True, on_delete=models.PROTECT)

    @property
    def number(self):
        return f"K{self.pk:03d}"


class IngredientUsage(models.Model):
    """Immutable allocation of a recipe ingredient to a particular paid order line."""
    item = models.ForeignKey(SaleItem, on_delete=models.PROTECT, related_name="ingredients")
    movement = models.OneToOneField("inventory.StockMovement", on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4)


class KioskDevice(models.Model):
    name = models.CharField(max_length=60, blank=True)
    active = models.BooleanField(default=True)
    layout = models.CharField(max_length=12, default="auto", choices=[
        ("auto", "Automatic"), ("portrait", "Portrait"), ("landscape", "Landscape")])
    printing = models.CharField(max_length=12, default="display", choices=[
        ("display", "Display only"), ("manual", "Manual"), ("auto", "Automatic"),
        ("silent", "Silent · managed browser")])
    paper = models.PositiveSmallIntegerField(default=80, choices=[(58, "58 mm"), (80, "80 mm")])
    copies = models.PositiveSmallIntegerField(default=1, choices=[(n, str(n)) for n in range(1, 4)])
    reprint = models.BooleanField(default=False)
    reset = models.PositiveSmallIntegerField(default=60, choices=[(n, f"{n} seconds") for n in (15, 30, 60, 90)])
    modes = models.CharField(max_length=5, default="both", choices=[
        ("both", "Both"), ("here", "Dine-in only"), ("away", "Takeout only")])
    seen = models.DateTimeField(null=True)
    test_until = models.DateTimeField(null=True)
    version = models.PositiveIntegerField(default=1)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    pairing_code = models.CharField(max_length=10, unique=True, null=True)
    warehouse = models.ForeignKey("stores.Warehouse", null=True, on_delete=models.PROTECT)
    operator = models.ForeignKey(USER, null=True, on_delete=models.PROTECT)
    expires_at = models.DateTimeField(db_index=True)


class KioskOrder(models.Model):
    cancelled_at = models.DateTimeField(null=True)
    cancelled_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    cancellation_reason = models.CharField(max_length=160, blank=True, default="")

    claim_terminal = models.ForeignKey("stores.POSTerminal", null=True, on_delete=models.SET_NULL)
    claim_token = models.UUIDField(null=True)
    claim_lease = models.UUIDField(null=True)
    claim_until = models.DateTimeField(null=True)

    slip = models.JSONField(default=dict)
    device = models.ForeignKey(KioskDevice, on_delete=models.PROTECT)
    reference = models.CharField(max_length=10, unique=True)
    request_id = models.UUIDField()
    created_at = models.DateTimeField(auto_now_add=True)
    dining = models.CharField(max_length=10)
    items = models.JSONField()
    sale = models.OneToOneField(Sale, null=True, on_delete=models.PROTECT)

    class Meta:
        indexes = [models.Index(fields=["sale", "created_at"], name="kiosk_pending_time")]
        constraints = [models.UniqueConstraint(fields=["device", "request_id"], name="kiosk_request_once")]


class WeighedPackage(TimeStampedModel):
    """One station sticker. A reprint keeps the same identity."""
    code = models.CharField(max_length=13, unique=True)
    warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.PROTECT)
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.PROTECT)
    batch = models.ForeignKey("inventory.Batch", null=True, on_delete=models.PROTECT)
    expiry = models.DateField(null=True)
    operator = models.ForeignKey(USER, on_delete=models.PROTECT)
    name = models.CharField(max_length=350)
    mode = models.CharField(max_length=10, default="legacy")
    run = models.UUIDField(null=True, db_index=True)
    reserved = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    deadline = models.DateTimeField(null=True, db_index=True)
    current_price = models.BooleanField(default=False)
    packaging_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    disposition = models.CharField(max_length=15, blank=True, default="")
    reason = models.CharField(max_length=255, blank=True, default="")
    closed_by = models.ForeignKey(USER, null=True, on_delete=models.PROTECT, related_name="+")
    closed_at = models.DateTimeField(null=True)
    replacement = models.OneToOneField("self", null=True, on_delete=models.PROTECT, related_name="original")

    @property
    def status(self):
        from django.utils import timezone
        if self.sale_item_id:
            return "sold"
        if self.disposition:
            return self.disposition
        if ((self.deadline and self.deadline <= timezone.now())
                or (self.expiry and self.expiry < timezone.localdate())):
            return "expired"
        return "shelf" if self.mode == "shelf" else "issued"

    gross_g = models.PositiveIntegerField()
    tare_g = models.PositiveIntegerField()
    rate = models.DecimalField(max_digits=14, decimal_places=2)
    sale_item = models.OneToOneField("SaleItem", null=True, on_delete=models.PROTECT)

    class Meta:
        indexes = [models.Index(fields=["warehouse", "-id"], name="weigh_history")]

    @property
    def kg(self):
        return Decimal(self.gross_g - self.tare_g).scaleb(-3)

    @property
    def amount(self):
        from apps.catalog.scales import total
        return total(self.rate, self.gross_g - self.tare_g)


class PackageRepack(TimeStampedModel):
    """An immutable, idempotent run of multiple shelf package sizes."""
    key = models.UUIDField(primary_key=True, editable=False)
    warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.PROTECT)
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.PROTECT)
    source_package = models.OneToOneField(WeighedPackage, null=True, blank=True,
                                         related_name="repack_run", on_delete=models.PROTECT)
    operator = models.ForeignKey(USER, on_delete=models.PROTECT)
    digest = models.CharField(max_length=64)
    reason = models.CharField(max_length=255)
