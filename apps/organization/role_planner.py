"""Owner-only job position recommendations. No branch or account grants."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.accounts.business_access import business_administration_role
from apps.core.entitlements import module_status
from apps.core.functional_roles import TEMPLATES, planning_actions, save_role, set_position_recommendations
from apps.core.models import BusinessRole
from apps.stores.models import BusinessEntity
from .models import JobPosition


LABELS = {
    "aes.retail.pos.open": "Open POS",
    "aes.retail.pos.hold": "Hold a sale",
    "aes.retail.pos.resume": "Resume a held sale",
    "aes.retail.catalog.view": "View products",
    "aes.retail.inventory.view": "View stock",
    "aes.retail.sales.view": "View sales",
}


def _save(request, position, revision, current):
    data = request.POST
    if data.get("revision") != revision:
        raise ValidationError("The role plan changed. Reload this page and review it before saving.")
    scope = {"actor": request.user, "business_id": position.business_entity_id}
    if data.get("operation") == "create":
        role = save_role(**scope, name=data.get("name"), actions=data.getlist("actions"))
        ids = [*current, role.pk]
    elif data.get("operation") == "update":
        try:
            ids = [int(value) for value in data.getlist("roles")]
            if any(pk < 1 or pk > 2**63 - 1 for pk in ids):
                raise ValueError
        except ValueError:
            raise ValidationError("Choose roles from this business.")
        if current.difference(ids) and data.get("confirm_removal") != "yes":
            raise ValidationError("Confirm removal of unchecked recommendations before saving.")
    else:
        raise ValidationError("Select a valid action.")
    set_position_recommendations(**scope, position_id=position.pk, role_ids=ids)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def planner(request, business_id, position_id):
    if business_administration_role(request.user, business_id) != "owner":
        raise PermissionDenied
    businesses = BusinessEntity.objects.filter(is_active=True, primary_owner=request.user)
    if request.method == "POST":
        # Serialize changes with the role services before reading the review state.
        businesses = businesses.select_for_update()
    entity = get_object_or_404(businesses, pk=business_id)
    position = get_object_or_404(JobPosition, business_entity=entity, pk=position_id, is_active=True)
    available = planning_actions(entity.pk)
    roles = list(BusinessRole.objects.filter(business=entity).order_by("name", "pk"))
    current = set(position.recommended_roles.filter(business=entity).values_list("pk", flat=True))
    revision = signing.Signer(salt="position-roles").sign_object([
        entity.pk, position.pk, position.title, sorted(current), sorted(available),
        [(role.pk, role.updated_at.isoformat()) for role in roles],
    ], compress=True)
    templates = {key: actions for key, actions in TEMPLATES.items() if available.issuperset(actions)}
    preset = request.GET.get("template")
    selected = templates.get(preset, ())
    name = preset.replace("_", " ").title() if preset in templates else ""
    checked = current
    error = ""
    if request.method == "POST":
        try:
            with transaction.atomic():
                _save(request, position, revision, current)
        except ValidationError as exc:
            error = " ".join(exc.messages)
            if request.POST.get("revision") == revision:
                if request.POST.get("operation") == "create":
                    name = request.POST.get("name", "")
                    selected = request.POST.getlist("actions")
                else:
                    checked = {role.pk for role in roles if str(role.pk) in request.POST.getlist("roles")}
        else:
            messages.success(request, "Recommendations saved. Staff access has not changed.")
            return redirect("organization:position_roles", business_id, position_id)

    for role in roles:
        role.checked = role.pk in checked
        role.recommended = role.pk in current
        actions = role.actions if isinstance(role.actions, list) else []
        role.labels = [label for key, label in LABELS.items() if key in actions and key in available]
        role.eligible = bool(actions) and len(role.labels) == len(actions)
    setup_hint = ""
    if not available:
        reason = module_status(business_id=entity.pk, key="aes.retail.catalog").reason
        setup_hint = {
            "no_subscription": "This business has no module subscription. Ask the platform administrator to enroll it in a plan.",
            "inactive": "The subscription or its plan is inactive. Ask the platform administrator to check its status.",
            "outside_term": "The subscription is outside its active dates. Ask the platform administrator to review the dates.",
        }.get(reason, "Ask the platform administrator to check the module registry and the retail modules enabled for this business.")
    sections = {}
    unavailable = []
    for module, title in (("pos", "Point of sale (POS)"), ("catalog", "Catalog"),
                          ("inventory", "Inventory"), ("sales", "Sales")):
        actions = [(key, label, key in selected, False) for key, label in LABELS.items()
                   if key.startswith(f"aes.retail.{module}.") and key in available]
        if actions:
            sections[title] = actions
        else:
            unavailable.append(title)
    return render(request, "organization/role_planner.html", {
        "entity": entity, "position": position, "planning": True, "roles": roles, "setup_hint": setup_hint,
        "revision": revision, "error": error, "current": current, "name": name,
        "presets": [(key, key.replace("_", " ").title()) for key in templates],
        "examples": [(key.replace("_", " ").title(), [LABELS[action] for action in actions])
                     for key, actions in TEMPLATES.items()] if not available else [],
        "sections": sections, "unavailable": unavailable,
    })
