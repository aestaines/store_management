from decimal import Decimal

from django.db.models import DecimalField, ExpressionWrapper, F, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from .models import GoodsReceipt, PurchasePayment, PurchaseReturn

MONEY = DecimalField(max_digits=16, decimal_places=2)


def _sub(model, field, ref):
    sub = model.objects.filter(**{ref: OuterRef("pk")}).order_by().values(ref).annotate(t=Sum(field)).values("t")[:1]
    return Coalesce(Subquery(sub, output_field=MONEY), Value(Decimal("0"), output_field=MONEY), output_field=MONEY)


def annotate_supplier_balance(queryset):
    """Adds `balance` = received - paid - returned for each supplier."""
    return queryset.annotate(
        received_sum=_sub(GoodsReceipt, "total", "purchase_order__supplier"),
        paid_sum=_sub(PurchasePayment, "amount", "supplier"),
        returned_sum=_sub(PurchaseReturn, "credit_amount", "supplier"),
    ).annotate(balance=ExpressionWrapper(F("received_sum") - F("paid_sum") - F("returned_sum"), output_field=MONEY))


def supplier_balance(supplier):
    received = GoodsReceipt.objects.filter(purchase_order__supplier=supplier).aggregate(t=Sum("total"))["t"] or Decimal("0")
    paid = PurchasePayment.objects.filter(supplier=supplier).aggregate(t=Sum("amount"))["t"] or Decimal("0")
    returned = PurchaseReturn.objects.filter(supplier=supplier).aggregate(t=Sum("credit_amount"))["t"] or Decimal("0")
    return received - paid - returned
