"""Internal tenant setup diagnostics. These decisions cannot authorize a user."""
from dataclasses import dataclass

from django.utils import timezone

from apps.stores.models import POSTerminal, Store, Warehouse
from .models import BusinessSubscription, RegisteredModule
from .module_manifests import PLUGINS
from .registry import validate


@dataclass(frozen=True)
class ModuleStatus:
    entitled: bool
    reason: str
    missing: tuple[str, ...] = ()

    @property
    def ready(self):
        return self.entitled and not self.missing


def deployment_catalog():
    """Require an exact match with the trusted, currently deployed contract."""
    definitions = validate(PLUGINS)
    installed = {}
    for row in RegisteredModule.objects.filter(available=True, enabled=True):
        item = definitions.get(row.key)
        if not item or not item.pop("deployable") or row.key == "aes.platform.users":
            continue
        if row.definition == item and row.plugin == row.key.rsplit(".", 1)[0]:
            installed[row.key] = item
    return installed


def required_modules(key, catalog):
    pending = [key]
    required = set()
    while pending:
        current = pending.pop()
        if current not in catalog:
            return None
        if current not in required:
            required.add(current)
            pending.extend(catalog[current]["requires"])
    return required


def subscription_snapshot(business_id):
    """Load once per resolution, never cache across requests."""
    subscription = BusinessSubscription.objects.select_related("plan").filter(
        business_id=business_id, business__is_active=True,
    ).first()
    modules = list(subscription.plan.modules.exclude(pk="aes.platform.users")) if subscription else []
    suspended = set(subscription.suspended_modules.values_list("pk", flat=True)) if subscription else set()
    return subscription, modules, suspended, deployment_catalog()


def module_status(*, business_id, key, branch_id=None, operator_id=None, snapshot=None):
    subscription, modules, suspended, catalog = snapshot or subscription_snapshot(business_id)
    if not subscription or subscription.business_id != business_id:
        return ModuleStatus(False, "no_subscription")
    now = timezone.now()
    if not subscription.is_active or not subscription.plan.is_active:
        return ModuleStatus(False, "inactive")
    if subscription.starts_at > now or (subscription.ends_at and now >= subscription.ends_at):
        return ModuleStatus(False, "outside_term")
    required = required_modules(key, catalog)
    if not required:
        return ModuleStatus(False, "unavailable")
    if required - {row.pk for row in modules}:
        return ModuleStatus(False, "outside_plan")
    if required & suspended:
        return ModuleStatus(False, "suspended")

    # Dependencies must be included. Only the requested task determines setup.
    setup = catalog[key]["setup"]
    if "branch" not in setup:
        return ModuleStatus(True, "ready")
    branch = Store.objects.filter(pk=branch_id, business_entity_id=business_id, is_active=True)
    if not branch.exists():
        return ModuleStatus(True, "setup", ("branch",))
    warehouses = Warehouse.objects.filter(store_id=branch_id, is_active=True)
    missing = []
    if "warehouse" in setup and not warehouses.exists():
        missing.append("warehouse")
    elif "default_warehouse" in setup and not warehouses.filter(is_default=True).exists():
        missing.append("default_warehouse")
    if "primary_branch" in setup:
        from .store_pos import ready
        if ready():
            from apps.accounts.models import User
            from apps.stores.business_workspace import branches
            operator = User.objects.filter(pk=operator_id, is_active=True).first()
            if not operator or not branches(operator, business_id).filter(pk=branch_id).exists():
                missing.append("branch_access")
        else:
            from apps.stores.owner_branch import primary_for_business
            if primary_for_business(operator_id, business_id) != branch_id:
                missing.append("primary_branch")
    if "terminal" in setup and not POSTerminal.objects.filter(store_id=branch_id, is_active=True).exists():
        missing.append("terminal")
    return ModuleStatus(True, "setup" if missing else "ready", tuple(missing))
