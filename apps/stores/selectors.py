from .models import Store


def get_active_store(user=None):
    """The store a user works in: their assigned store, else the default, else the first active one."""
    if user is not None and getattr(user, "store_id", None):
        store = Store.objects.filter(pk=user.store_id, is_active=True).first()
        if store:
            return store
    return Store.objects.filter(is_active=True).order_by("-is_default", "id").first()
