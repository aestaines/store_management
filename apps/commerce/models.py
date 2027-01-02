"""Online requests and payment coordination, separate from financial posting."""
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q


class PaymentMethod(models.TextChoices):
    CASH_PICKUP = "cash_pickup", "Cash on pickup"
    COD = "cod", "Cash on delivery"
    GCASH = "gcash", "GCash"
    MAYA = "maya", "Maya"
    BANK = "bank_transfer", "Bank transfer"
    CARD_PICKUP = "card_pickup", "Card at pickup"
    CREDIT = "customer_credit", "Customer credit"


def default_payment_channels():
    return {PaymentMethod.CASH_PICKUP: "", PaymentMethod.COD: ""}


class StorefrontOrdering(models.Model):
    storefront = models.OneToOneField("customers.CustomerStorefront", on_delete=models.CASCADE, related_name="ordering")
    branch = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    enabled = models.BooleanField(default=False)
    pickup = models.BooleanField(default=True)
    delivery = models.BooleanField(default=False)
    payment_channels = models.JSONField(default=default_payment_channels, blank=True)
    delivery_origin = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=Q(enabled=False) | Q(pickup=True) | Q(delivery=True),
                                   name="commerce_enabled_has_method"),
        ]


class Cart(models.Model):
    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    storefront = models.ForeignKey("customers.CustomerStorefront", on_delete=models.CASCADE)
    branch = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    revision = models.UUIDField(default=uuid.uuid4, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [models.UniqueConstraint(fields=["buyer", "storefront", "branch"],
                                               name="commerce_cart_scope_unique")]


class CartLine(models.Model):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="lines")
    listing = models.ForeignKey("customers.CustomerCatalogListing", on_delete=models.CASCADE)
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    selling_unit_id = models.PositiveBigIntegerField()
    selected = models.BooleanField(default=True)
    menu_selection = models.JSONField(default=dict, blank=True)
    menu_key = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["cart", "listing", "menu_key"], name="commerce_cart_config_unique"),
            models.CheckConstraint(condition=Q(quantity__gt=0, quantity__lte=Decimal("1000000")),
                                   name="commerce_cart_quantity_valid"),
        ]


class OrderRequest(models.Model):
    class Kind(models.TextChoices):
        ORDER = "order", "Regular order request"
        RFQ = "rfq", "Request for quotation"

    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        REVIEW = "review", "Under review"
        CONFIRMED = "confirmed", "Confirmed"
        READY = "ready", "Ready for pickup"
        DISPATCHED = "dispatched", "Out for delivery"
        COMPLETED = "completed", "Completed"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    class Method(models.TextChoices):
        PICKUP = "pickup", "Pickup"
        DELIVERY = "delivery", "Delivery"

    class Preparation(models.TextChoices):
        LEGACY = "", "Legacy order"
        QUEUED = "queued", "Awaiting preparation"
        PREPARING = "preparing", "Preparing"
        PREPARED = "prepared", "Prepared"

    preparation = models.CharField(max_length=12, choices=Preparation.choices, blank=True, default="")
    preparing_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    preparing_at = models.DateTimeField(null=True, blank=True)
    prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    prepared_at = models.DateTimeField(null=True, blank=True)
    driver = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    driver_assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    driver_assigned_at = models.DateTimeField(null=True, blank=True)
    driver_started_at = models.DateTimeField(null=True, blank=True, editable=False)
    handed_over_at = models.DateTimeField(null=True, blank=True)
    handed_over_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    handover_note = models.CharField(max_length=500, blank=True)
    delivery_proof_required = models.BooleanField(default=False)
    delivery_proof_key = models.CharField(max_length=150, blank=True, editable=False)
    delivery_origin = models.JSONField(default=dict, blank=True)
    delivery_destination = models.JSONField(default=dict, blank=True)
    driver_location = models.JSONField(default=dict, blank=True, editable=False)
    driver_location_at = models.DateTimeField(null=True, blank=True, editable=False)
    driver_tracking_key = models.UUIDField(null=True, blank=True, editable=False)

    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    submission_key = models.UUIDField(unique=True, editable=False)
    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    storefront = models.ForeignKey("customers.CustomerStorefront", on_delete=models.PROTECT)
    business = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    branch = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    relationship = models.ForeignKey("customers.CustomerRelationship", on_delete=models.PROTECT, null=True, blank=True)
    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, null=True, blank=True)
    fulfillment_warehouse = models.ForeignKey("stores.Warehouse", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    sale = models.OneToOneField("sales.Sale", on_delete=models.PROTECT, null=True, blank=True, related_name="online_order")
    storefront_name = models.CharField(max_length=150)
    branch_name = models.CharField(max_length=150)
    customer_name = models.CharField(max_length=150)
    currency = models.CharField(max_length=12)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SUBMITTED)
    method = models.CharField(max_length=8, choices=Method.choices)
    requested_date = models.DateField(null=True, blank=True)
    price_agreed_at = models.DateTimeField(null=True, blank=True)
    contact = models.CharField(max_length=100)
    address = models.CharField(max_length=300, blank=True)
    note = models.CharField(max_length=500, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        ordering = ["-created_at", "-pk"]
        indexes = [
            models.Index(fields=["business", "branch", "status", "created_at"], name="commerce_seller_queue"),
            models.Index(fields=["buyer", "created_at"], name="commerce_buyer_history"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(relationship__isnull=True, customer__isnull=True) | Q(relationship__isnull=False, customer__isnull=False), name="commerce_request_customer_pair"),
            models.CheckConstraint(condition=Q(kind__in=["order", "rfq"]), name="commerce_request_kind"),
            models.CheckConstraint(condition=Q(status__in=["submitted", "review", "confirmed", "ready", "dispatched", "completed", "rejected", "cancelled"]),
                                   name="commerce_request_status"),
            models.CheckConstraint(condition=(Q(method="pickup", address="") |
                                              (Q(method="delivery") & ~Q(address=""))),
                                   name="commerce_request_delivery_address"),
        ]

    @property
    def number(self):
        return "REQ-" + self.reference.hex[:12].upper()

    @property
    def product_subtotal(self):
        prices = [line.subtotal for line in self.lines.all()]
        known = [price for price in prices if price is not None]
        return sum(known, Decimal("0.00")) if known else None

    @property
    def has_unpriced_lines(self):
        return any(line.reference_price is None for line in self.lines.all())

    def __str__(self):
        return self.number


class OrderLine(models.Model):
    class PriceKind(models.TextChoices):
        RETAIL = "retail", "Retail price"
        TRADE = "trade", "Wholesale price"
        QUOTE = "quote", "Price on request"

    order = models.ForeignKey(OrderRequest, on_delete=models.PROTECT, related_name="lines")
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.PROTECT)
    name = models.CharField(max_length=310)
    size = models.CharField(max_length=40, blank=True, default="")
    color = models.CharField(max_length=40, blank=True, default="")
    unit = models.CharField(max_length=10)
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    reference_price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    price_kind = models.CharField(max_length=8, choices=PriceKind.choices)
    menu_selection = models.JSONField(default=dict, blank=True)
    menu_key = models.CharField(max_length=64, blank=True, default="")
    menu_label = models.TextField(blank=True, default="")

    class Meta:
        default_permissions = ()
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["order", "variant", "menu_key"], name="commerce_order_config_unique"),
            models.CheckConstraint(condition=Q(quantity__gt=0, quantity__lte=Decimal("1000000")),
                                   name="commerce_order_quantity_valid"),
            models.CheckConstraint(condition=(Q(price_kind="quote", reference_price__isnull=True) |
                                  Q(price_kind__in=["retail", "trade"], reference_price__gte=0,
                                    reference_price__isnull=False)), name="commerce_order_reference_price"),
        ]

    @property
    def subtotal(self):
        return None if self.reference_price is None else (self.quantity * self.reference_price).quantize(Decimal("0.01"))


class PaymentArrangement(models.Model):
    """An order-specific settlement arrangement, not a fund entry or invoice."""
    class Status(models.TextChoices):
        CONFIRMATION = "confirmation", "Awaiting seller confirmation"
        DUE = "due", "Awaiting payment"
        REVIEW = "proof_review", "Payment proof under review"
        VERIFIED = "verified", "Transfer verified"
        DECLINED = "declined", "Payment proof declined"
        COLLECTED = "collected", "Payment received at fulfillment"
        CREDIT_PENDING = "credit_pending", "Credit sale recording required"
        CREDIT_LINKED = "credit_linked", "Credit sale recorded"
        NO_CHARGE = "no_charge", "No payment required"
        CANCELLED = "cancelled", "Cancelled"

    order = models.OneToOneField(OrderRequest, on_delete=models.PROTECT, related_name="payment_arrangement")
    method = models.CharField(max_length=20, choices=PaymentMethod.choices)
    amount = models.DecimalField(max_digits=24, decimal_places=2)
    instructions = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.CONFIRMATION)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField(null=True)
    collection_reference = models.CharField(max_length=100, blank=True)
    credit_receivable = models.OneToOneField("obligations.Receivable", null=True, blank=True,
                                            on_delete=models.PROTECT, related_name="online_order_payment")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=Q(amount__gte=0), name="commerce_payment_nonnegative"),
            models.CheckConstraint(condition=Q(method__in=PaymentMethod.values), name="commerce_payment_method"),
            models.CheckConstraint(condition=Q(status="credit_linked", credit_receivable__isnull=False, method="customer_credit") |
                                   (~Q(status="credit_linked") & Q(credit_receivable__isnull=True)),
                                   name="commerce_payment_credit_link"),
        ]


class TransferProof(models.Model):
    class Status(models.TextChoices):
        REVIEW = "review", "Under review"
        VERIFIED = "verified", "Verified"
        DECLINED = "declined", "Declined"

    arrangement = models.ForeignKey(PaymentArrangement, on_delete=models.PROTECT, related_name="proofs")
    reference = models.CharField(max_length=100)
    proof_key = models.CharField(max_length=150, editable=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.REVIEW)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField(null=True)
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        ordering = ["-pk"]
        constraints = [
            models.CheckConstraint(condition=Q(status="review", reviewed_by__isnull=True, reviewed_at__isnull=True) |
                Q(status__in=["verified", "declined"], reviewed_by__isnull=False, reviewed_at__isnull=False),
                name="commerce_proof_review_state"),
        ]


class OrderNotice(models.Model):
    """Buyer-only order activity; recipient identity is derived from the order."""
    order = models.ForeignKey(OrderRequest, on_delete=models.PROTECT, related_name="notices")
    PAYMENT_EVENTS = [
        ("payment_review", "Payment proof submitted"),
        ("payment_verified", "Transfer verified"),
        ("payment_declined", "Payment proof declined"),
        ("payment_collected", "Payment recorded at fulfillment"),
        ("credit_linked", "Credit sale recorded"),
        ("sale_posted", "Order posted to sales"),
        ("preparing", "Order being prepared"),
        ("prepared", "Order prepared"),
        ("picked_up", "Order picked up"),
        ("delivered", "Order delivered"),
        ("cod_reported", "Driver reported COD cash received"),
    ]
    status = models.CharField(max_length=24, choices=OrderRequest.Status.choices + PAYMENT_EVENTS)
    occurrence = models.CharField(max_length=32, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        default_permissions = ()
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["order", "status", "occurrence"], name="commerce_notice_event_unique"),
        ]

class DriverCashCollection(models.Model):
    """Full COD cash reported in driver custody; never a treasury credit or sale."""
    order = models.OneToOneField(OrderRequest, on_delete=models.PROTECT, related_name="driver_cash")
    driver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(max_digits=24, decimal_places=2)
    reference = models.CharField(max_length=80)
    reported_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        ordering = ["-reported_at", "-pk"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="driver_cash_positive")]

    @property
    def remitted(self):
        from django.db.models import Sum
        return self.remittances.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    @property
    def outstanding(self):
        return self.amount - self.remitted


class DriverCashRemittance(models.Model):
    """An immutable receipt of cash counted by the business owner."""
    collection = models.ForeignKey(DriverCashCollection, on_delete=models.PROTECT, related_name="remittances")
    key = models.UUIDField(unique=True, editable=False)
    amount = models.DecimalField(max_digits=24, decimal_places=2)
    reference = models.CharField(max_length=80)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        ordering = ["-received_at", "-pk"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="driver_remittance_positive"),
            models.UniqueConstraint(fields=["collection", "reference"], name="driver_remittance_reference"),
        ]
