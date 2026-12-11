"""Store scoping: staff assigned to a store only see that store's records.

Users who can manage settings (owners, super administrators) and users without an
assigned store see every store.
"""


def scoped_store_id(user):
    if getattr(user, "store_id", None) and not user.has_perm("accounts.manage_settings"):
        return user.store_id
    return None


def scope_store(queryset, user, field="store"):
    store_id = scoped_store_id(user)
    return queryset.filter(**{field: store_id}) if store_id else queryset
