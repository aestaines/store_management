"""Product-scoped POS choices. Prices are stored as decimal strings."""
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
