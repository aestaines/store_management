"""Presentation-only grouping of the already authorized navigation."""
from collections import Counter

from django import template
from django.utils.text import slugify

register = template.Library()

GROUP_ICONS = {
    "overview": "fa-gauge-high",
    "sales": "fa-receipt",
    "catalog": "fa-box-open",
    "inventory": "fa-boxes-stacked",
    "purchasing": "fa-truck",
    "business": "fa-building",
    "administration": "fa-sitemap",
    "invoice management": "fa-file-invoice",
    "promotions": "fa-tags",
    "expenses": "fa-wallet",
    "reports": "fa-chart-line",
    "finance": "fa-landmark",
    "funds & treasury": "fa-landmark",
}


@register.simple_tag
def sidebar_groups(nav):
    """Preserve sequence and metadata; never derive or add a destination."""
    result = []
    seen = Counter()
    group = None
    for item in nav or ():
        if item["type"] == "section":
            label = item["label"]
            slug = slugify(label) or "section"
            seen[slug] += 1
            group = {
                "type": "group",
                "label": label,
                "key": f"{slug}-{seen[slug]}",
                "icon": GROUP_ICONS.get(label.casefold(), "fa-folder"),
                "links": [],
                "active": False,
            }
            result.append(group)
        elif item["type"] == "link":
            if group is None:
                result.append(item)
            else:
                group["links"].append(item)
                group["active"] = group["active"] or bool(item.get("active"))
    # Permission filtering or custom placement can leave an empty heading.
    return [item for item in result if item["type"] != "group" or item["links"]]
