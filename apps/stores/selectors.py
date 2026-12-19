from .models import Store, BusinessEntity


def get_active_store(user=None):
    """Require explicit operational scope once the installation has a business owner."""
    if user is not None and BusinessEntity.objects.filter(primary_owner__isnull=False).exists():
        from apps.accounts.tenant_access import tenant_primary_store
        return tenant_primary_store(user)
    if user is not None and getattr(user, "store_id", None):
        store = Store.objects.filter(pk=user.store_id, is_active=True).first()
        if store:
            return store
    return Store.objects.filter(is_active=True).order_by("-is_default", "id").first()
