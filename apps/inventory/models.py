from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class Batch(TimeStampedModel):
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.PROTECT, related_name="batches")
    batch_number = models.CharField(max_length=60)
    expiry_date = models.DateField(null=True, blank=True)
    received_date = models.DateField(auto_now_add=True)

    class Meta:
        ordering = ["expiry_date", "id"]
        verbose_name_plural = "batches"
        constraints = [models.UniqueConstraint(fields=["variant", "batch_number"], name="uniq_batch_per_variant")]

    def __str__(self):
        return f"{self.batch_number}"


class StockLevel(TimeStampedModel):
    """Current quantity of one variant (and batch) in one warehouse, in the product's base unit."""

    warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.PROTECT, related_name="stock_levels")
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.PROTECT, related_name="stock_levels")
    batch = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.PROTECT, related_name="stock_levels")
    lot_key = models.PositiveBigIntegerField(default=0, editable=False,
                                             help_text="Batch id, or 0 when the stock has no batch (keeps uniqueness working on MySQL).")
    quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)

    packed = models.DecimalField(max_digits=14, decimal_places=3, default=0, editable=False)
    quarantined = models.DecimalField(max_digits=14, decimal_places=3, default=0, editable=False)
    quarantine_version = models.PositiveBigIntegerField(default=0, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(packed=0) | models.Q(
                packed__gt=0, quantity__gte=models.F("packed") + models.F("quarantined")),
                name="valid_packed_balance"),
            models.UniqueConstraint(fields=["warehouse", "variant", "lot_key"], name="uniq_stock_level"),
            models.CheckConstraint(
                condition=models.Q(quarantined=0) | models.Q(
                    quarantined__gt=0, quarantined__lte=models.F("quantity"), batch__isnull=False),
                name="valid_quarantined_balance",
            ),
        ]
        indexes = [models.Index(fields=["variant", "warehouse"])]

    def save(self, *args, **kwargs):
        self.lot_key = self.batch_id or 0
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.variant} @ {self.warehouse}: {self.quantity}"


class StockMovement(models.Model):
    """The inventory ledger. Every change to a StockLevel has exactly one movement."""

    class Type(models.TextChoices):
        OPENING = "opening", "Opening stock"
        PURCHASE_RECEIPT = "purchase_receipt", "Purchase receipt"
        POS_SALE = "pos_sale", "POS sale"
        CUSTOMER_RETURN = "customer_return", "Customer return"
        SUPPLIER_RETURN = "supplier_return", "Supplier return"
        ADJUSTMENT = "adjustment", "Manual adjustment"
        TRANSFER_IN = "transfer_in", "Transfer in"
        TRANSFER_OUT = "transfer_out", "Transfer out"
        DAMAGED = "damaged", "Damaged goods"
        EXPIRED = "expired", "Expired goods"

    warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.PROTECT, related_name="movements")
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.PROTECT, related_name="movements")
    batch = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.PROTECT, related_name="movements")
    movement_type = models.CharField(max_length=20, choices=Type.choices, db_index=True)
    quantity = models.DecimalField(max_digits=14, decimal_places=3, help_text="Signed, in the base unit.")
    balance_after = models.DecimalField(max_digits=14, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    reference_type = models.CharField(max_length=30, blank=True)
    reference_id = models.CharField(max_length=40, blank=True)
    reference_label = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="stock_movements")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["variant", "created_at"]), models.Index(fields=["reference_type", "reference_id"])]

    def __str__(self):
        return f"{self.get_movement_type_display()} {self.quantity} {self.variant}"


class StockReservation(models.Model):
    """Sale, kiosk and storefront holds in shared base-unit inventory."""

    KIOSK_MINUTES = 15

    @classmethod
    def expired_kiosks(cls):
        from datetime import timedelta
        from django.utils import timezone
        return models.Q(reference_type="kiosk", created_at__lte=timezone.now() - timedelta(minutes=cls.KIOSK_MINUTES))

    @classmethod
    def active(cls):
        from django.utils import timezone
        return cls.objects.exclude(cls.expired_kiosks()).exclude(expires_at__lte=timezone.now())

    warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.CASCADE, related_name="reservations")
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.CASCADE, related_name="reservations")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    reference_type = models.CharField(max_length=30)
    reference_id = models.CharField(max_length=40)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["variant", "warehouse"]), models.Index(fields=["reference_type", "reference_id"])]


class StockTransfer(TimeStampedModel):
    request_key = models.UUIDField(null=True, unique=True, editable=False)
    number = models.CharField(max_length=20, unique=True, null=True, blank=True)
    from_warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.PROTECT, related_name="transfers_out")
    to_warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.PROTECT, related_name="transfers_in")
    status = models.CharField(max_length=12, default="completed")
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.number or f"Transfer {self.pk}"


class TransferEvent(models.Model):
    transfer = models.ForeignKey(StockTransfer, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    action = models.CharField(max_length=16)
    note = models.CharField(max_length=255, blank=True)
    lines = models.JSONField(default=list)


class StockTransferItem(models.Model):
    transfer = models.ForeignKey(StockTransfer, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    received = models.DecimalField(max_digits=14, decimal_places=3, default=0)

    @property
    def remaining(self):
        return self.quantity - self.received


class StockCount(TimeStampedModel):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        PENDING = "pending", "Pending approval"
        APPLIED = "applied", "Applied"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=20, unique=True, null=True, blank=True)
    warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.PROTECT, related_name="counts")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    applied_at = models.DateTimeField(null=True, blank=True)
    blind = models.BooleanField(default=False)
    requires_review = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=0)
    counters = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+", blank=True)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    submitted_at = models.DateTimeField(null=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    review_note = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.number or f"Count {self.pk}"


class StockCountItem(models.Model):
    count = models.ForeignKey(StockCount, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    expected_quantity = models.DecimalField(max_digits=14, decimal_places=3)
    counted_quantity = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)

    class Meta:
        ordering = ["variant__product__name", "batch__expiry_date", "id"]

    @property
    def difference(self):
        return None if self.counted_quantity is None else self.counted_quantity - self.expected_quantity


class WasteReason(models.Model):
    branch = models.ForeignKey("stores.Store", on_delete=models.CASCADE)
    label = models.CharField(max_length=60)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["branch", "label"], name="unique_waste_reason")]


class StockAdjustment(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING = "pending", "Pending approval"
        APPROVED = "approved", "Approved and posted"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"
        DIRECT = "direct", "Posted directly"

    key = models.CharField(max_length=32, unique=True)
    branch = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.PROTECT)
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=12, choices=Status.choices)
    submitted_at = models.DateTimeField(null=True)
    acknowledged = models.BooleanField(default=False)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    remarks = models.CharField(max_length=500, blank=True)
    evidence = models.BinaryField(null=True)
    photo = models.BinaryField(null=True)
    # Preserve the quantities, units, tracking rules and labels the requester saw.
    lines = models.JSONField()
    search_text = models.TextField()

    class Meta:
        ordering = ["-updated_at", "-pk"]
        indexes = [models.Index(fields=["branch", "status", "updated_at"], name="adj_branch_queue")]

    @property
    def reference(self):
        return f"ADJ-{self.key[:10]}"
