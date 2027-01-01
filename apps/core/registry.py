"""Explicit deployment inventory. No plugin imports from database values."""
import re

from django.db import transaction
from django.urls import NoReverseMatch, reverse

from apps.accounts.business_permissions import DELEGABLE_PERMISSIONS
from apps.accounts.roles import MODULE_PERMISSIONS
from . import application_registry
from .application_groups import catalog_groups
from .models import RegisteredModule
from .module_manifests import PLUGINS, SETUP


LIFECYCLE = {"planned", "development", "testing", "beta", "released",
             "maintenance", "deprecated", "retired"}


def validate(plugins):
    """Compile canonical module definitions before touching any rows."""
    permissions = {f"accounts.{code}" for code, _ in MODULE_PERMISSIONS}
    names = set()
    definitions = {}
    routes = set()
    for plugin in plugins:
        if (not re.fullmatch(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*", plugin.key)
                or plugin.status not in LIFECYCLE or not plugin.publisher.strip()
                or type(plugin.contract_version) is not int or plugin.contract_version != 1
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
            delegates = dict(module.delegates)
            if (len(delegates) != len(module.delegates) or delegates.keys() - actions.keys()
                    or set(delegates.values()) - DELEGABLE_PERMISSIONS):
                raise ValueError(f"Invalid business permission reference for {key}")
            if len(set(module.setup)) != len(module.setup) or set(module.setup) - SETUP.keys():
                raise ValueError(f"Invalid setup requirements for {key}")
            definitions[key] = dict(
                version=plugin.version, status=plugin.status, label=module.label,
                publisher=plugin.publisher, contract_version=plugin.contract_version,
                route=module.route, actions=actions, delegates=delegates,
                requires=sorted(module.requires), setup=list(module.setup),
            )

    pending = set(definitions)
    while pending:
        ready = set()
        for key in pending:
            dependencies = set(definitions[key]["requires"])
            if dependencies - definitions.keys():
                raise ValueError(f"Missing dependency for {key}")
            if not dependencies & pending:
                definition = definitions[key]
                definition["deployable"] = (
                    definition["status"] in {"released", "deprecated"}
                    and all(definitions[dep]["deployable"] for dep in dependencies)
                )
                ready.add(key)
        if not ready:
            raise ValueError(f"Cyclic dependencies: {sorted(pending)}")
        pending -= ready
    if not definitions.get("aes.platform.help", {}).get("deployable"):
        raise ValueError("Protected help module missing or unavailable")
    return definitions


def grouped_deployment_manifest():
    """Validate the built-in module and application contracts together."""
    modules = validate(PLUGINS)
    applications = application_registry.validate_applications(application_registry.APPLICATIONS, modules)
    return modules, applications, catalog_groups(applications)


def deployment_manifest():
    modules, applications, _ = grouped_deployment_manifest()
    return modules, applications


@transaction.atomic
def synchronize(plugins=PLUGINS, *, dry_run=True):
    # Custom plugin inventories can be independent of the built-in applications.
    if plugins is PLUGINS:
        definitions, _ = deployment_manifest()
    else:
        definitions = validate(plugins)
    query = RegisteredModule.objects.order_by("key")
    if not dry_run:
        query = query.select_for_update()
    rows = {row.key: row for row in query}
    changes = []
    for key, definition in sorted(definitions.items()):
        plugin = key.rsplit(".", 1)[0]
        row = rows.get(key)
        available = definition.pop("deployable")
        if row and row.available == available and row.definition == definition and row.plugin == plugin:
            continue
        operation = "update" if row else "create"
        if row and row.available != available:
            operation = "enable" if available else "disable"
        changes.append((operation, key))
        if not dry_run:
            RegisteredModule.objects.update_or_create(
                key=key, defaults=dict(plugin=plugin, definition=definition, available=available)
            )
    for key, row in rows.items():
        if key not in definitions and row.available:
            changes.append(("disable", key))
            if not dry_run:
                row.available = False
                row.save(update_fields=["available"])
    return changes
