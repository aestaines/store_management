"""Presentation only; never use these labels to authorize requests."""
from django.conf import settings

from apps.core.action_registry import CATALOG, COMMERCE, INVENTORY, POS, SALES, action_for
from apps.core.page_action_registry import page_for_action
from apps.core.page_registry import BY_KEY


def module_title(key):
    return key.rsplit(".", 1)[-1].replace("_", " ").title()


def describe_capability(capability):
    resource = capability.resource
    contract = action_for(resource.module_id, resource.code, capability.action.code)
    page = BY_KEY.get(page_for_action(contract.key)) if contract else None
    flag = None
    if contract and resource.module_id == CATALOG and resource.code == "products":
        if contract.action in {
            "view", "create", "update", "view_cost", "update_cost", "activate", "deactivate",
        }:
            flag = "ERP_CATALOG_PRODUCTS_PILOT_ENABLED"
    elif contract and resource.module_id == INVENTORY and resource.code == "stock":
        if contract.action == "view":
            flag = "ERP_INVENTORY_OVERVIEW_PILOT_ENABLED"
    status = "Not connected to the new runtime"
    if flag:
        status = "Reviewed pilot enabled" if getattr(settings, flag, False) else "Reviewed pilot disabled"
    if contract and resource.module_id == INVENTORY:
        from apps.core.store_inventory import enabled, reviewed_keys
        if contract.key in reviewed_keys():
            status = "Reviewed pilot enabled" if enabled() else "Reviewed pilot disabled"
    if contract and resource.module_id == POS:
        from apps.core.store_pos import ready
        status = "Available" if ready() else "Awaiting platform activation"
    if contract and resource.module_id == SALES:
        from apps.core.store_sales import enabled
        status = "Available" if enabled() else "Awaiting platform activation"
    if contract and resource.module_id == COMMERCE:
        from apps.core import store_commerce
        if contract == store_commerce.CONFIGURE:
            status = "Owner only"
        else:
            status = ("Available" if store_commerce.enabled() and store_commerce.synchronized()
                      else "Awaiting platform activation")
    if contract:
        from apps.core import store_fulfillment
        for area, (_, contracts) in store_fulfillment.PAGES.items():
            if contract in contracts:
                status = ("Available" if store_fulfillment.store_commerce.enabled()
                          and store_fulfillment.synchronized(area) else "Awaiting platform activation")
    return {
        "label": contract.label if contract else capability.action.name,
        "page_label": page.label if page else "",
        "runtime_status": status,
    }
