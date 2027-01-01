"""Business and branch boundaries shared by supplier and purchasing operations."""
from django.core.exceptions import PermissionDenied
from django.db.models import F, Q

from apps.catalog.business_scope import business_variants
from apps.catalog.models import ProductVariant
from apps.core.scope import scope_store
from apps.stores.models import BusinessEntity, Warehouse
from apps.stores.selectors import get_active_store
from apps.suppliers.models import Supplier

from .models import (GoodsReceipt, PurchaseOrder, PurchaseOrderItem, PurchasePayment,
                     PurchaseReturn, PurchaseReturnItem)


class PurchaseScope:
    def __init__(self, user, *, branch=None):
        store = branch if branch is not None else get_active_store(user)
        if store is None:
            # Allow unassigned supplier setup only in a legacy installation.
            if BusinessEntity.objects.exists():
                raise PermissionDenied
            self.business_id = None
        else:
            self.business_id = store.business_entity_id
        warehouses = Warehouse.objects.filter(store__business_entity_id=self.business_id)
        if branch is not None:
            # Staff actions may explicitly select an assigned non-primary branch.
            from apps.accounts.tenant_access import tenant_stores
            if not tenant_stores(user, workspace_business=self.business_id).filter(pk=branch.pk, business_entity_id=self.business_id).exists():
                raise PermissionDenied
            warehouses = warehouses.filter(store=branch)
        elif self.business_id is not None:
            if BusinessEntity.objects.filter(primary_owner__isnull=False).exists():
                from apps.accounts.tenant_access import tenant_stores
                warehouses = warehouses.filter(store__in=tenant_stores(user))
            elif user.store_id != store.pk:
                raise PermissionDenied
            else:
                warehouses = warehouses.filter(store=store)
        self.warehouses = warehouses if branch is not None else scope_store(warehouses, user, "store")
        self.suppliers = Supplier.objects.filter(business_entity_id=self.business_id)
        self.variants = business_variants(ProductVariant.objects.filter(product__made_to_order=False), self.business_id)

    def orders(self):
        invalid = PurchaseOrderItem.objects.exclude(
            variant__product__business_entity_id=self.business_id
        ).values("purchase_order_id")
        return PurchaseOrder.objects.filter(
            warehouse__in=self.warehouses, supplier__business_entity_id=self.business_id,
        ).exclude(pk__in=invalid)

    def receipts(self):
        return GoodsReceipt.objects.filter(
            purchase_order__in=self.orders(), warehouse_id=F("purchase_order__warehouse_id"),
        )

    def payments(self):
        return PurchasePayment.objects.filter(supplier__business_entity_id=self.business_id).filter(
            Q(purchase_order__isnull=True) |
            Q(purchase_order__in=self.orders(), purchase_order__supplier_id=F("supplier_id"))
        )

    def returns(self):
        invalid = PurchaseReturnItem.objects.exclude(
            variant__product__business_entity_id=self.business_id
        ).values("purchase_return_id")
        return PurchaseReturn.objects.filter(
            supplier__business_entity_id=self.business_id, warehouse__in=self.warehouses,
        ).exclude(pk__in=invalid).filter(
            Q(purchase_order__isnull=True) |
            Q(purchase_order__in=self.orders(), purchase_order__supplier_id=F("supplier_id"))
        )
