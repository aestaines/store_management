import datetime as dt
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Sum

from apps.core.models import TimeStampedModel

USER = settings.AUTH_USER_MODEL


def _sum(qs, field):
    return qs.aggregate(t=Sum(field))["t"] or Decimal("0")


class PurchaseOrder(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING = "pending", "Pending approval"
        APPROVED = "approved", "Approved"
        PARTIAL = "partial", "Partially received"
        RECEIVED = "received", "Fully received"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=20, unique=True, null=True, blank=True)
    supplier = models.ForeignKey("suppliers.Supplier", on_delete=models.PROTECT, related_name="orders")
    warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.PROTECT, related_name="purchase_orders",
                                  help_text="Where the goods will be delivered.")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT, db_index=True)
    order_date = models.DateField(default=dt.date.today)
    expected_date = models.DateField(null=True, blank=True)
    discount_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    tax_rate = models.DecimalField("Tax rate (%)", max_digits=5, decimal_places=2, default=0)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    tax_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    notes = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    approved_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.number or f"PO {self.pk}"

    @property
    def is_draft(self):
        return self.status == self.Status.DRAFT

    @property
    def can_receive(self):
        return self.status in (self.Status.APPROVED, self.Status.PARTIAL)

    @property
    def can_cancel(self):
        return self.status in (self.Status.DRAFT, self.Status.PENDING, self.Status.APPROVED) and not self.receipts.exists()

    @property
    def received_total(self):
        return _sum(self.receipts.filter(warehouse_id=self.warehouse_id), "total")

    @property
    def paid_total(self):
        return _sum(self.payments.filter(supplier_id=self.supplier_id), "amount")

    @property
    def returned_total(self):
        return _sum(self.returns.filter(supplier_id=self.supplier_id,
                                        warehouse__store__business_entity_id=self.supplier.business_entity_id), "credit_amount")

    @property
    def balance_due(self):
        return self.received_total - self.paid_total - self.returned_total


class PurchaseOrderItem(models.Model):
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey("catalog.UnitOfMeasurement", on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0.001"))])
    unit_cost = models.DecimalField("Cost per unit", max_digits=14, decimal_places=4, validators=[MinValueValidator(0)])
    received_quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)

    class Meta:
        ordering = ["id"]

    @property
    def line_total(self):
        return (self.quantity * self.unit_cost).quantize(Decimal("0.01"))

    @property
    def remaining_quantity(self):
        return self.quantity - self.received_quantity


class GoodsReceipt(TimeStampedModel):
    number = models.CharField(max_length=20, unique=True, null=True, blank=True)
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="receipts")
    warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.PROTECT, related_name="goods_receipts")
    received_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    received_at = models.DateTimeField(auto_now_add=True)
    note = models.CharField(max_length=255, blank=True)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0,
                                help_text="Amount owed to the supplier for this delivery (with discount and tax).")

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.number or f"GRN {self.pk}"


class GoodsReceiptItem(models.Model):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="items")
    po_item = models.ForeignKey(PurchaseOrderItem, on_delete=models.PROTECT, related_name="receipt_items")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    base_quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4)
    batch_number = models.CharField(max_length=60, blank=True)
    expiry_date = models.DateField(null=True, blank=True)


class PurchasePayment(TimeStampedModel):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        BANK = "bank_transfer", "Bank transfer"
        GCASH = "gcash", "GCash"
        MAYA = "maya", "Maya"
        CHECK = "check", "Check"

    supplier = models.ForeignKey("suppliers.Supplier", on_delete=models.PROTECT, related_name="payments")
    purchase_order = models.ForeignKey(PurchaseOrder, null=True, blank=True, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    method = models.CharField(max_length=15, choices=Method.choices, default=Method.CASH)
    reference = models.CharField(max_length=80, blank=True)
    paid_on = models.DateField(default=dt.date.today)
    note = models.CharField(max_length=255, blank=True)
    recorded_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-paid_on", "-id"]


class PurchaseReturn(TimeStampedModel):
    number = models.CharField(max_length=20, unique=True, null=True, blank=True)
    supplier = models.ForeignKey("suppliers.Supplier", on_delete=models.PROTECT, related_name="returns")
    purchase_order = models.ForeignKey(PurchaseOrder, null=True, blank=True, on_delete=models.PROTECT, related_name="returns")
    warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.PROTECT, related_name="purchase_returns")
    reason = models.CharField(max_length=255)
    credit_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    created_by = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.number or f"Return {self.pk}"


class PurchaseReturnItem(models.Model):
    purchase_return = models.ForeignKey(PurchaseReturn, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey("catalog.UnitOfMeasurement", on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    base_quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4)

    @property
    def line_total(self):
        return (self.quantity * self.unit_cost).quantize(Decimal("0.01"))
