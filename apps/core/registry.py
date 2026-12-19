"""Explicit deployment inventory. No plugin imports from database values."""
import re
from dataclasses import dataclass

from django.db import transaction
from django.urls import NoReverseMatch, reverse

from apps.accounts.roles import MODULE_PERMISSIONS
from .models import RegisteredModule


@dataclass(frozen=True)
class Module:
    key: str
    label: str
    route: str
    actions: tuple[tuple[str, str | None], ...]
    requires: tuple[str, ...] = ()


@dataclass(frozen=True)
class Plugin:
    key: str
    version: str
    modules: tuple[Module, ...]


PLUGINS = (
    Plugin("aes.platform", "1.0.0", (
        Module("help", "Help & FAQ", "core:help_center", (("view", None),)),
        Module("dashboard", "Dashboard", "dashboard:index",
               (("view", "accounts.view_dashboard"),)),
        Module("organization", "Organization", "organization:index",
               (("view", None),)),
    )),
    Plugin("aes.retail", "1.0.0", (
        Module("pos", "POS Terminal", "sales:pos", (("open", "accounts.use_pos"),)),
    )),
)


def validate(plugins):
    """Compile canonical module definitions before touching any rows."""
    permissions = {f"accounts.{code}" for code, _ in MODULE_PERMISSIONS}
    names = set()
    definitions = {}
    routes = set()
    for plugin in plugins:
        if (not re.fullmatch(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*", plugin.key)
                or len(plugin.key) > 80 or plugin.key in names or not plugin.modules
                or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", plugin.version)):
            raise ValueError(f"Invalid or duplicate plugin {plugin.key}")
        names.add(plugin.key)
        for module in plugin.modules:
            key = f"{plugin.key}.{module.key}"
            if (not re.fullmatch(r"[a-z][a-z0-9_]*", module.key)
                    or len(key) > 100 or key in definitions or not module.label.strip()
                    or not module.actions or len(set(module.requires)) != len(module.requires)):
                raise ValueError(f"Invalid or duplicate module {key}")
            if module.route in routes or ":" not in module.route:
                raise ValueError(f"Invalid or duplicate entry route {module.route}")
            try:
                reverse(module.route)
            except NoReverseMatch as exc:
                raise ValueError(f"Unresolvable entry route {module.route}") from exc
            routes.add(module.route)
            actions = {}
            for action, legacy in module.actions:
                if (not re.fullmatch(r"[a-z][a-z0-9_]*", action) or action in actions
                        or (legacy is not None and legacy not in permissions)):
                    raise ValueError(f"Invalid action or permission {key}.{action}")
                actions[action] = legacy
            definitions[key] = dict(version=plugin.version, label=module.label,
                                    route=module.route, actions=actions,
                                    requires=sorted(module.requires))

    pending = set(definitions)
    while pending:
        ready = set()
        for key in pending:
            dependencies = set(definitions[key]["requires"])
            if dependencies - definitions.keys():
                raise ValueError(f"Missing dependency for {key}")
            if not dependencies & pending:
                ready.add(key)
        if not ready:
            raise ValueError(f"Cyclic dependencies: {sorted(pending)}")
        pending -= ready
    return definitions


@transaction.atomic
def synchronize(plugins=PLUGINS, *, dry_run=True):
    definitions = validate(plugins)
    if "aes.platform.help" not in definitions:
        raise ValueError("Protected help module missing")
    rows = {row.key: row for row in RegisteredModule.objects.select_for_update().order_by("key")}
    changes = []
    for key, definition in sorted(definitions.items()):
        plugin = key.rsplit(".", 1)[0]
        row = rows.get(key)
        if row and row.available and row.definition == definition and row.plugin == plugin:
            continue
        changes.append(("update" if row else "create", key))
        if not dry_run:
            RegisteredModule.objects.update_or_create(
                key=key, defaults=dict(plugin=plugin, definition=definition, available=True)
            )
    for key, row in rows.items():
        if key not in definitions and row.available:
            changes.append(("disable", key))
            if not dry_run:
                row.available = False
                row.save(update_fields=["available"])
    return changes
