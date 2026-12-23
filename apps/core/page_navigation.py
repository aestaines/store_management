"""Shadow sidebar builder. Not connected to production navigation.

Only explicitly reviewed pilot routes may be considered. The caller must
supply a validated workspace and a set of routes whose backend enforcement
has been reviewed. Never fall back to legacy permissions.
"""
from .navigation import NAVIGATION, _link
from .page_registry import page_for_route
from .module_navigation import arrange
from .page_route_authorization import resolve_page_route_access


def build_page_navigation(*, actor, branch, current="", reviewed_routes=(), apply_arrangement=False):
    if (not getattr(actor, "is_authenticated", False)
            or not actor.is_active or actor.is_superuser
            or branch is None or not branch.business_entity_id
            or not branch.is_active):
        return []
    reviewed = frozenset(reviewed_routes)

    def visible(item):
        route = item["url"]
        if route not in reviewed or item.get("platform_only"):
            return False
        return resolve_page_route_access(
            actor=actor, business_id=branch.business_entity_id,
            branch_id=branch.pk, route_name=route,
        ).granted

    def link(item):
        result = _link(item, current)
        definition = page_for_route(item["url"])
        if definition is not None:
            result["module_key"] = definition.module
        return result

    result = []
    for entry in NAVIGATION:
        if "section" in entry:
            links = [link(item) for item in entry["items"] if visible(item)]
            if links:
                result.append({"type": "section", "label": entry["section"]})
                result.extend(links)
        elif visible(entry):
            result.append(link(entry))
    return arrange(result) if apply_arrangement and result else result
