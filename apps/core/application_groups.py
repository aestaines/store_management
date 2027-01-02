"""Presentation groups only. Membership never creates or changes a grant."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Group:
    key: str
    label: str
    members: tuple[str, ...]


# Declaration order controls group display. References are stable keys.
SUITES = (
    Group("retail", "Retail Management", ("retail_pos", "inventory", "procurement", "ecommerce", "delivery")),
    Group("supply", "Supply Chain", ("inventory", "procurement", "delivery")),
    Group("people", "Human Capital", ("hris", "attendance", "payroll")),
    Group("finance", "Financial Management", ("accounting",)),
    Group("administration", "Business Administration", ("business_admin",)),
    Group("productivity", "Corporate Productivity", ("collaboration",)),
    Group("education", "Education Management", ("education",)),
    Group("fleet", "Fleet Management", ("transportation",)),
    Group("workshop", "Workshop Management", ("automotive",)),
)

_SHARED = ("people", "finance", "administration", "productivity")
INDUSTRIES = (
    Group("retail", "Retail", ("retail", "supply", *_SHARED)),
    Group("education", "Education", ("education", "retail", "supply", *_SHARED)),
    Group("transportation", "Transportation", ("fleet", "supply", *_SHARED)),
    Group("automotive", "Automotive Services", ("workshop", "retail", "supply", *_SHARED)),
)


def _index(groups, targets, kind):
    result = {}
    for group in groups:
        if (not isinstance(group, Group) or not isinstance(group.key, str)
                or not re.fullmatch(r"[a-z][a-z0-9_]{0,79}", group.key)
                or group.key in result or not isinstance(group.label, str)
                or not group.label.strip()):
            raise ValueError(f"Invalid or duplicate {kind} identity: {group!r}")
        members = group.members
        if (not isinstance(members, tuple) or not members
                or not all(isinstance(key, str) for key in members)
                or len(set(members)) != len(members)):
            raise ValueError(f"Invalid members for {kind} {group.key}")
        missing = set(members) - targets.keys()
        if missing:
            raise ValueError(f"Unknown references for {kind} {group.key}: {sorted(missing)}")
        result[group.key] = group
    return result


def catalog_groups(applications):
    """Build JSON-ready references from the ordered, validated application map."""
    suites = _index(SUITES, applications, "suite")
    industries = _index(INDUSTRIES, suites, "industry")
    rows = []
    for industry in industries.values():
        keys = {key for suite in industry.members for key in suites[suite].members}
        rows.append({
            "key": industry.key, "label": industry.label, "suites": industry.members,
            "applications": [key for key in applications if key in keys],
        })
    return {
        "suites": [
            {"key": suite.key, "label": suite.label, "applications": suite.members}
            for suite in suites.values()
        ],
        "industries": rows,
    }
