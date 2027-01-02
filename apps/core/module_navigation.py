"""Apply presentation only to links already authorized by the workspace."""
from django.core.exceptions import PermissionDenied
from django.urls import reverse

from .models import RegisteredModule
from .module_manifests import PLUGINS

ENTRY = {module.route: f"{plugin.key}.{module.key}" for plugin in PLUGINS for module in plugin.modules}
RETAIL = {key.split(".")[-1]: key for key in ENTRY.values() if key.startswith("aes.retail.")}


def module_key(route):
    namespace, _, view = route.partition(":")
    if namespace == "commerce":
        return "aes.commerce.delivery" if view.startswith("delivery") else "aes.commerce.orders"
    if namespace == "obligations":
        return "aes.platform.obligations"
    if namespace == "treasury":
        return "aes.platform.treasury"
    if route == "sales:hold_list":
        from .store_sales import enabled
        if enabled():
            return "aes.retail.sales"
    if namespace == "sales" and (
        view == "pos" or view.startswith(("hold_", "api_terminal_"))
        or view in {"api_lookup", "api_search", "api_preview", "api_payment_proof_upload", "api_checkout", "api_hold"}
    ):
        return "aes.retail.pos"
    return ENTRY.get(route) or RETAIL.get(namespace)


class ModuleAvailabilityMiddleware:
    """Explicit platform shutdown of a retail module also blocks direct requests."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        key = module_key(request.resolver_match.view_name)
        if key in RETAIL.values() and RegisteredModule.objects.filter(pk=key, enabled=False).exists():
            raise PermissionDenied("This module is disabled.")


def arrange(nav):
    from .navigation import NAVIGATION
    settings = {m.pk: m for m in RegisteredModule.objects.exclude(
        enabled=True, sidebar_group="", sort_order=0, label_override="")}
    if not settings:
        return nav
    routes = {reverse(item["url"]): item["url"] for group in NAVIGATION for item in group.get("items", [group])}
    sections = {"": []}
    for group in NAVIGATION:
        if "section" in group:
            sections[group["section"]] = []
    section = ""
    for link in nav:
        if link["type"] == "section":
            section = link["label"]
            continue
        route = routes.get(link["href"], "")
        row = settings.get(link.get("module_key") or module_key(route))
        target, order = section, 0
        if row:
            if not row.enabled:
                continue
            target = row.sidebar_group or section
            order = row.sort_order
            if row.label_override and (route in ENTRY or link.get("module_key")):
                link = dict(link, label=row.label_override)
        sections.setdefault(target, []).append((order, link))
    result = []
    for name, links in sections.items():
        if name and links:
            result.append({"type": "section", "label": name})
        result.extend(link for _, link in sorted(links, key=lambda pair: pair[0]))
    return result
