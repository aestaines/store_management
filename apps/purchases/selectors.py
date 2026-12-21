from decimal import Decimal

from django.db.models import DecimalField, ExpressionWrapper, F, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from .models import GoodsReceipt, PurchasePayment, PurchaseReturn

MONEY = DecimalField(max_digits=16, decimal_places=2)


def _sub(records, field, ref):
    sub = records.filter(**{ref: OuterRef("pk")}).order_by().values(ref).annotate(t=Sum(field)).values("t")[:1]
    return Coalesce(Subquery(sub, output_field=MONEY), Value(Decimal("0"), output_field=MONEY), output_field=MONEY)


def annotate_supplier_balance(queryset, *, scope=None):
    """Adds `balance` = received - paid - returned for each supplier."""
    receipts = scope.receipts() if scope else GoodsReceipt.objects.all()
    payments = scope.payments() if scope else PurchasePayment.objects.all()
    returns = scope.returns() if scope else PurchaseReturn.objects.all()
    return queryset.annotate(
        received_sum=_sub(receipts, "total", "purchase_order__supplier"),
        paid_sum=_sub(payments, "amount", "supplier"),
        returned_sum=_sub(returns, "credit_amount", "supplier"),
    ).annotate(balance=ExpressionWrapper(F("received_sum") - F("paid_sum") - F("returned_sum"), output_field=MONEY))


def supplier_balance(supplier, *, scope=None):
    suppliers = type(supplier).objects.filter(pk=supplier.pk)
    return annotate_supplier_balance(suppliers, scope=scope).get().balance
