from functools import cache

from django.conf import settings

from .navigation import build_navigation, sidebar_groups


def app_context(request):
    ctx = {"APP_NAME": settings.APP_NAME}
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        from apps.stores.selectors import get_active_store

        match = getattr(request, "resolver_match", None)
        current = ""
        if match and match.url_name:
            current = f"{match.namespace}:{match.url_name}" if match.namespace else match.url_name
        ctx["nav"] = build_navigation(user, current)
        ctx["sidebar_groups"] = sidebar_groups(ctx["nav"])

        # Resolve only when the profile or a group-less user's header needs it.
        from apps.accounts.role_display import business_roles_by_user

        @cache
        def my_business_roles():
            return business_roles_by_user([user.pk])[user.pk]

        ctx["my_business_roles"] = my_business_roles
        store = get_active_store(user)
        ctx["active_store"] = store
        ctx["CURRENCY"] = store.currency_symbol if store else "₱"
    return ctx
