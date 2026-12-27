from decimal import Decimal

from django.db.models import DecimalField, ExpressionWrapper, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from .models import GoodsReceipt, PurchasePayment, PurchaseReturn

MONEY = DecimalField(max_digits=16, decimal_places=2)


def _sub(records, field, ref):
    sub = records.filter(**{ref: OuterRef("pk")}).order_by().values(ref).annotate(t=Sum(field)).values("t")[:1]
    return Coalesce(Subquery(sub, output_field=MONEY), Value(Decimal("0"), output_field=MONEY), output_field=MONEY)


def annotate_order_balance(orders):
    """Calculate each order independently so multiple receipts and payments cannot multiply totals."""
    return orders.annotate(
        received_sum=_sub(GoodsReceipt.objects.filter(warehouse_id=F("purchase_order__warehouse_id")),
                          "total", "purchase_order_id"),
        paid_sum=_sub(PurchasePayment.objects.filter(supplier_id=F("purchase_order__supplier_id")),
                      "amount", "purchase_order_id"),
        credit_sum=_sub(PurchaseReturn.objects.filter(supplier_id=F("purchase_order__supplier_id"),
                        warehouse_id=F("purchase_order__warehouse_id")), "credit_amount", "purchase_order_id"),
    ).annotate(order_due=F("received_sum") - F("paid_sum") - F("credit_sum"))


def annotate_supplier_balance(queryset, *, scope=None):
    """Adds `balance` = received - paid - returned for each supplier."""
    # Supplier-level payments have no branch. Aggregate the entire business,
    # while keeping individual orders and receipt details branch-restricted.
    receipts = GoodsReceipt.objects.filter(warehouse_id=F("purchase_order__warehouse_id"))
    payments = PurchasePayment.objects.all()
    returns = PurchaseReturn.objects.all()
    if scope is not None:
        queryset = queryset.filter(business_entity_id=scope.business_id)
        linked = Q(purchase_order__isnull=True) | Q(
            purchase_order__supplier_id=F("supplier_id"),
            purchase_order__warehouse__store__business_entity_id=scope.business_id,
        )
        receipts = receipts.filter(warehouse__store__business_entity_id=scope.business_id)
        payments = payments.filter(linked)
        returns = returns.filter(linked, warehouse__store__business_entity_id=scope.business_id)
    return queryset.annotate(
        received_sum=_sub(receipts, "total", "purchase_order__supplier"),
        paid_sum=_sub(payments, "amount", "supplier"),
        returned_sum=_sub(returns, "credit_amount", "supplier"),
    ).annotate(balance=ExpressionWrapper(F("received_sum") - F("paid_sum") - F("returned_sum"), output_field=MONEY))


def supplier_balance(supplier, *, scope=None):
    suppliers = type(supplier).objects.filter(pk=supplier.pk)
    return annotate_supplier_balance(suppliers, scope=scope).get().balance
