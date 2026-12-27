"""Keep promotion ownership, product coverage and store coverage consistent."""
from django.core.exceptions import PermissionDenied
from django.db.models import Q

from apps.core.scope import scoped_store_id
from apps.stores.models import BusinessEntity, Store
from apps.stores.workspace import choices, current

from .models import Promotion


def business_promotions(business_id):
    from apps.catalog.business_scope import business_products
    invalid_products = Promotion.products.through.objects.exclude(
        product__in=business_products(business_id),
    ).values("promotion_id")
    invalid_stores = Promotion.stores.through.objects.exclude(
        store__business_entity_id=business_id,
    ).values("promotion_id")
    return Promotion.objects.filter(business_entity_id=business_id).exclude(
        pk__in=invalid_products,
    ).exclude(pk__in=invalid_stores)


class PromotionScope:
    def __init__(self, user, request=None):
        workspace = getattr(request, "promotion_scope", None)
        if workspace:
            from apps.accounts.business_access import business_administration_role
            self.business_id = workspace.business_id
            owner = business_administration_role(user, self.business_id) == "owner"
            report = request.resolver_match.view_name.startswith("promotions:report")
            self.branch_id = None if owner and not report else workspace.branch_id
            self.stores = Store.objects.filter(business_entity_id=self.business_id, is_active=True).order_by("name")
            if self.branch_id:
                self.stores = self.stores.filter(pk=self.branch_id)
            return
        self.business_id = None
        stores = Store.objects.filter(is_active=True)
        self.branch_id = scoped_store_id(user) if user else None
        if BusinessEntity.objects.exists():
            if user is None or user.is_superuser:
                raise PermissionDenied
            branch = current(request) if request else choices(user).filter(pk=user.store_id).first()
            if branch is None:
                raise PermissionDenied
            self.business_id = branch.business_entity_id
            stores = stores.filter(business_entity_id=self.business_id)
            if self.branch_id or stores.exclude(pk__in=choices(user)).exists():
                self.branch_id = branch.pk
        if self.branch_id:
            stores = stores.filter(pk=self.branch_id)
        self.stores = stores.order_by("name")

    def visible(self):
        qs = business_promotions(self.business_id)
        if self.branch_id:
            qs = qs.filter(Q(stores__isnull=True) | Q(stores=self.branch_id))
        return qs.distinct()

    def manageable(self):
        qs = business_promotions(self.business_id)
        if self.branch_id:
            other = Promotion.stores.through.objects.exclude(store_id=self.branch_id)
            qs = qs.filter(stores=self.branch_id).exclude(pk__in=other.values("promotion_id"))
        return qs.distinct()
