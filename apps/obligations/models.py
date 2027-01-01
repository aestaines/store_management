from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.core.models import TimeStampedModel


class PayableTerm(TimeStampedModel):
    """Explicit order-level payment date, not the expected delivery date."""
    order = models.OneToOneField("purchases.PurchaseOrder", on_delete=models.PROTECT, related_name="payable_term")
    due_on = models.DateField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)


class SupplierSettlement(TimeStampedModel):
    payment = models.OneToOneField("purchases.PurchasePayment", on_delete=models.PROTECT,
                                   related_name="treasury_settlement")
    fund_entry = models.OneToOneField("treasury.FundEntry", on_delete=models.PROTECT,
                                      related_name="supplier_settlement")


class Receivable(TimeStampedModel):
    """Outstanding debt from verified external documents or a linked credit sale."""
    sale = models.OneToOneField("sales.Sale", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="credit_receivable")
    store = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT)
    reference = models.CharField(max_length=100)
    issued_on = models.DateField()
    due_on = models.DateField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    note = models.CharField(max_length=255)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ["due_on", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["customer", "reference"], name="receivable_customer_ref"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="receivable_positive"),
            models.CheckConstraint(condition=Q(due_on__gte=F("issued_on")), name="receivable_due_after_issue"),
        ]


class CustomerCollection(TimeStampedModel):
    receivable = models.ForeignKey(Receivable, on_delete=models.PROTECT, related_name="collections")
    fund_entry = models.OneToOneField("treasury.FundEntry", on_delete=models.PROTECT,
                                      related_name="customer_collection")
