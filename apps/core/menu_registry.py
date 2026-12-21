"""Register trusted menu metadata independently of the current user's permissions."""
from django.urls import NoReverseMatch, reverse

from .models import MenuItem
from .module_navigation import module_key
from .navigation import NAVIGATION


def definitions():
    for order, entry in enumerate(NAVIGATION, 1):
        parent = None
        if "section" in entry:
            parent = entry.get("menu_code")
            if not parent:
                raise ValueError(f"Missing stable code for {entry['section']}")
            yield None, MenuItem(code=parent, name=entry["section"],
                                 menu_type=MenuItem.Kind.GROUP, sort_order=order)
        for index, item in enumerate(entry.get("items", [entry]), 1):
            route = item["url"]
            try:
                reverse(route)
            except NoReverseMatch as exc:
                raise ValueError(f"Unknown menu destination: {route}") from exc
            yield parent, MenuItem(
                code=item.get("menu_code", "page-" + route.replace(":", "-")),
                name=item["label"], icon=item["icon"], menu_type=MenuItem.Kind.PAGE,
                route_name=route, module_id=module_key(route), sort_order=index if parent else order,
            )


def sync_menus(*, dry_run):
    """Called inside the module command's transaction after manifest validation."""
    query = MenuItem.objects.order_by("pk")
    if not dry_run:
        query = query.select_for_update()
    rows = {row.code: row for row in query}
    routes = {}
    for row in rows.values():
        if row.route_name:
            routes.setdefault(row.route_name, set()).add(row.code)

    expected = set()
    additions = []
    for parent, item in definitions():
        code = item.code
        if code in expected:
            raise ValueError(f"Duplicate menu code: {code}")
        expected.add(code)
        if item.route_name:
            owners = routes.setdefault(item.route_name, set())
            if owners - {code}:
                raise ValueError(f"Menu destination already registered: {item.route_name}")
            owners.add(code)
        existing = rows.get(code)
        if existing:
            if (existing.menu_type, existing.route_name, existing.module_id) != (
                item.menu_type, item.route_name, item.module_id
            ):
                raise ValueError(f"Conflicting menu identity: {code}. Review before synchronizing.")
            continue  # Preserve administrator labels, placement, visibility and ordering.
        # Preview can reference modules and groups that have yet to be inserted.
        if dry_run:
            item.full_clean(exclude=["module", "parent"])
        else:
            if parent:
                item.parent = rows[parent]
            item.save()
        rows[code] = item
        additions.append(code)
    return additions, sorted(rows.keys() - expected)
