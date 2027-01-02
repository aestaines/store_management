"""Product-scoped menu choices shared by POS, kiosk and online ordering."""
import hashlib
import json
import re
from decimal import Decimal


ROW_FIELDS = ("group_name", "group_mode", "choice_name", "choice_price")


def read_groups(post):
    columns = [post.getlist(field) for field in ROW_FIELDS]
    if len({len(column) for column in columns}) != 1 or len(columns[0]) > 60:
        raise ValueError("Use up to 60 complete option rows.")
    groups = {}
    for row in zip(*columns):
        name, mode, choice, price = (field.strip() for field in row)
        if not name or not choice or max(len(name), len(choice)) > 40 or mode not in ("one", "many"):
            raise ValueError("Enter a group and choice of up to 40 characters for each row.")
        if not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,2})?", price):
            raise ValueError("Enter a non-negative extra price with up to two decimal places.")
        group = groups.setdefault(name.casefold(), {"name": name, "mode": mode, "choices": []})
        if mode != group["mode"]:
            raise ValueError(f"Use the same selection rule for every option in {name}.")
        if any(item["name"].casefold() == choice.casefold() for item in group["choices"]):
            raise ValueError(f"Remove the duplicate choice in {name}.")
        group["choices"].append({"name": choice, "price": format(Decimal(price), ".2f")})
    return list(groups.values())


def revision(groups):
    return hashlib.sha256(json.dumps(groups, sort_keys=True).encode()).hexdigest()[:24] if groups else ""


def configurable_variants(queryset):
    """One base SKU per configured made-to-order product on browsing menus.

    Ordinary inventory variants and made-to-order products without choices retain
    every SKU. This is a visibility rule, not an archive or inventory mutation.
    """
    from django.db.models import Q
    return queryset.filter(Q(product__made_to_order=False) | Q(product__menu_groups=[]) | Q(is_default=True))


def validate_selection(product, selection):
    """Validate the exact reviewed option revision and canonical picks."""
    groups = product.menu_groups
    if not groups and selection is None:
        return (), Decimal("0"), ""
    if (not groups or not product.made_to_order or not isinstance(selection, dict)
            or selection.get("revision") != revision(groups)):
        raise ValueError(f"Remove and re-add {product.name} to review current choices.")
    picks = selection.get("picks")
    note = selection.get("note", "")
    if (not isinstance(picks, list) or len(picks) != len(groups)
            or not isinstance(note, str) or len(note) > 120 or not note.isprintable()):
        raise ValueError("Invalid product choices or instructions.")
    extra = Decimal("0")
    labels = []
    for group, indexes in zip(groups, picks):
        choices = group["choices"]
        if (not isinstance(indexes, list) or len(indexes) > len(choices)
                or any(type(i) is not int or not 0 <= i < len(choices) for i in indexes)
                or sorted(set(indexes)) != indexes
                or (group["mode"] == "one" and len(indexes) != 1)):
            raise ValueError(f"Review your choices for {group['name']}.")
        if indexes:
            labels.append(group["name"] + ": " + ", ".join(choices[i]["name"] for i in indexes))
            extra += sum(Decimal(choices[i]["price"]) for i in indexes)
    if note.strip():
        labels.append("Note: " + note.strip())
    return (tuple(map(tuple, picks)), note.strip()), extra, " · ".join(labels)
