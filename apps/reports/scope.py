"""Reporting boundaries for workspace and legacy installations."""
from django.core.exceptions import PermissionDenied
from django.db.models import F, Q

from apps.core.scope import scope_store
from apps.purchases.models import PurchaseOrder
from apps.purchases.scope import PurchaseScope
from apps.sales.models import Sale, SaleItem, SaleReturn, SaleReturnItem
from apps.stores.models import BusinessEntity, Store
from apps.stores.workspace import current


def business_sales(business_id, stores):
    """Exclude inconsistent receipts as a whole so headers and lines agree."""
    invalid = SaleItem.objects.exclude(
        variant__product__business_entity_id=business_id
    ).values("sale_id")
    return Sale.objects.filter(
        store__in=stores, store__business_entity_id=business_id, warehouse__store_id=F("store_id"),
    ).filter(
        Q(customer__isnull=True) | Q(customer__business_entity_id=business_id)
    ).exclude(pk__in=invalid)


def branch_sales(branch):
    return business_sales(branch.business_entity_id, [branch.pk])


def returns_for(sales):
    invalid = SaleReturnItem.objects.exclude(
        sale_item__sale_id=F("sale_return__sale_id")
    ).values("sale_return_id")
    return SaleReturn.objects.filter(sale__in=sales).exclude(pk__in=invalid)


class ReportScope:
    def __init__(self, request):
        user = request.user
        branch = None
        if BusinessEntity.objects.exists():
            branch = current(request)
            if branch is None or user.is_superuser:
                raise PermissionDenied
        # Explicit branch selection requires both membership and active assignment.
        self.purchases = PurchaseScope(user, branch=branch)
        self.warehouses = self.purchases.warehouses
        self.business_id = self.purchases.business_id
        if branch is None:
            self.stores = scope_store(Store.objects.all(), user, "pk")
            self.sales = Sale.objects.filter(store__in=self.stores, warehouse__store_id=F("store_id"))
        else:
            self.stores = Store.objects.filter(pk=branch.pk)
            self.sales = branch_sales(branch)

    def purchase_rows(self, slug):
        if slug == "supplier-purchases":
            return self.purchases.receipts(), "purchase_order__supplier"
        orders = self.purchases.orders()
        if slug == "supplier-balances":
            orders = orders.filter(status__in=(PurchaseOrder.Status.PARTIAL, PurchaseOrder.Status.RECEIVED))
        return orders, "supplier"

    def returns(self):
        return returns_for(self.sales)
