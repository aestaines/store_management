from django.conf import settings

from .navigation import build_navigation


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
        store = get_active_store(user)
        ctx["active_store"] = store
        ctx["CURRENCY"] = store.currency_symbol if store else "₱"
    return ctx
