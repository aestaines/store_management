"""Registration is platform-provisioned. Owners manage their own setup."""
from django.core.exceptions import PermissionDenied

from apps.accounts.business_access import business_entities_for_user
from .models import BusinessEntity, Store, Warehouse, POSTerminal


def owned_businesses(user):
    return business_entities_for_user(user).filter(primary_owner=user)


class SetupScope:
    @classmethod
    def for_request(cls, request):
        from .business_workspace_session import selected_business_id
        return cls(request.user, business_id=selected_business_id(request))

    def __init__(self, user, *, business_id=None):
        self.platform = user.is_superuser
        self.entities = BusinessEntity.objects.all()
        self.stores = Store.objects.all()
        self.warehouses = Warehouse.objects.all()
        self.terminals = POSTerminal.objects.all()
        if not self.platform:
            self.entities = owned_businesses(user)
            if business_id is not None:
                self.entities = self.entities.filter(pk=business_id)
                if not self.entities.exists():
                    raise PermissionDenied
            if not self.entities.exists() and not user.has_perm("accounts.manage_settings"):
                raise PermissionDenied
            self.stores = self.stores.filter(business_entity__in=self.entities)
            self.warehouses = self.warehouses.filter(store__in=self.stores)
            self.terminals = self.terminals.filter(store__in=self.stores)

    def restrict(self, form):
        if self.platform:
            return form
        if not self.entities.exists():
            raise PermissionDenied
        if isinstance(form.instance, BusinessEntity):
            # Deactivation would lock the owner out of the business.
            form.fields["is_active"].disabled = True
            return form
        branch = isinstance(form.instance, Store)
        field = form.fields["business_entity" if branch else "store"]
        field.required = True
        field.help_text = "Choose the business for this branch." if branch else field.help_text
        allowed = self.entities if branch else self.stores
        if form.instance.pk:
            # Existing records cannot be moved between tenants by editing setup.
            parent = form.instance.business_entity_id if branch else form.instance.store_id
            allowed = allowed.filter(pk=parent)
        field.queryset = field.queryset.filter(pk__in=allowed)
        return form


def regulatory_entities(user):
    """Intersect existing regulatory permissions with business authority."""
    if user.is_superuser or not BusinessEntity.objects.filter(primary_owner__isnull=False).exists():
        return BusinessEntity.objects.all()
    from apps.accounts.business_permission_service import has_business_permission
    entities = business_entities_for_user(user)
    return entities.filter(pk__in=[e.pk for e in entities if has_business_permission(user, e, "regulatory.manage")])
