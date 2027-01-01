"""Read model for the job position capability editor.

Callers must authorize tenant access before invoking this internal selector.
Only registered resource/action combinations are displayed.
"""
from apps.core.models import ResourceCapability
from apps.core.entitlements import module_status, subscription_snapshot
from .models import JobPosition
from .permission_presentation import describe_capability, module_title


def build_capability_matrix(*, business_id, position_id):
    position = JobPosition.objects.get(pk=position_id, business_entity_id=business_id)
    selected = set(position.capability_grants.filter(is_active=True).values_list("capability_id", flat=True))
    modules = {}
    snapshot = subscription_snapshot(business_id)
    entitlement = {}
    capabilities = ResourceCapability.objects.select_related(
        "resource__module", "action",
    ).filter(
        is_active=True, resource__is_active=True, action__is_active=True,
        resource__module__available=True, resource__module__enabled=True,
    ).order_by("resource__module_id", "resource__name", "resource_id", "action__code")
    for capability in capabilities:
        resource = capability.resource
        if resource.module_id not in entitlement:
            entitlement[resource.module_id] = module_status(
                business_id=business_id, key=resource.module_id, snapshot=snapshot,
            ).entitled
        if not entitlement[resource.module_id]:
            continue
        module = modules.setdefault(resource.module_id, {
            "key": resource.module_id, "resources": {},
        })
        row = module["resources"].setdefault(resource.pk, {
            "id": resource.pk, "code": resource.code, "name": resource.name,
            "actions": [],
        })
        row["actions"].append({
            "id": capability.pk, "code": capability.action.code,
            "name": capability.action.name, "selected": capability.pk in selected,
            **describe_capability(capability),
        })
    return [
        {"key": module["key"], "label": module_title(module["key"]),
         "resources": list(module["resources"].values())}
        for module in modules.values()
    ]
