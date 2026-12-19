"""Owner-only editing of role proposals. Operational authorization is unchanged."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.organization.models import JobPosition
from .functional_roles import (
    REVIEWED, TEMPLATES, _eligible, _owner, save_role, set_position_recommendations,
)
from .models import BusinessRole

GROUPS = (
    ("Point of sale", "cash-register", "pos", (("open", "Open POS"), ("hold", "Hold sale"),
                                               ("resume", "Resume sale"))),
    ("Catalog", "box-open", "catalog", (("view", "View products"),)),
    ("Inventory", "boxes-stacked", "inventory", (("view", "View stock"),)),
    ("Sales", "receipt", "sales", (("view", "View transactions"),)),
)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def role_workspace(request, business_id, role_id=None, position_id=None):
    business = _owner(request.user, business_id)
    roles = list(BusinessRole.objects.filter(business=business).annotate(
        uses=Count("branchroleassignment", filter=Q(branchroleassignment__is_active=True)),
    ).order_by("name", "pk"))
    positions = JobPosition.objects.filter(business_entity=business, is_active=True).order_by("title", "pk")
    position = get_object_or_404(positions, pk=position_id) if position_id is not None else None
    role = None
    if role_id is not None:
        role = get_object_or_404(BusinessRole, business=business, pk=role_id)
    available = _eligible(business_id, tuple(REVIEWED))
    for item in roles:
        item.eligible = bool(item.actions) and set(item.actions) <= available
    initial = request.GET.get("template", "") if not role and not position else ""
    choices = [(key, key.replace("_", " ").title()) for key, actions in TEMPLATES.items()
               if set(actions) <= available]
    if initial not in dict(choices):
        initial = ""
    name = role.name if role else dict(choices).get(initial, "")
    selected = role.actions if role else TEMPLATES.get(initial, ())
    previous = sorted(position.recommended_roles.values_list("pk", flat=True)) if position else []
    picked = previous
    state = [business_id, role_id, position_id, previous, sorted(available),
             [[r.pk, r.updated_at.isoformat(), r.uses] for r in roles if position or r.pk == role_id]]
    token = signing.Signer(salt="role-workspace").signature(repr(state))
    error = ""
    stale = False
    if request.method == "POST":
        if request.POST.get("revision") != token:
            stale = True
            error = "The configuration changed. Reload this page and review it before saving."
        else:
            try:
                if position:
                    values = request.POST.getlist("roles")
                    if any(not s.isascii() or not s.isdecimal() or len(s) > 18 for s in values):
                        raise ValidationError("Select valid roles.")
                    picked = [int(s) for s in values]
                    set_position_recommendations(actor=request.user, business_id=business_id,
                                                 position_id=position.pk, role_ids=picked)
                    messages.success(request, "Recommendations saved. Personnel assignments are unchanged.")
                    return redirect("core:role_recommend", business_id, position.pk)
                name = request.POST.get("name", "")
                selected = request.POST.getlist("actions")
                saved = save_role(actor=request.user, business_id=business_id, role_id=role_id,
                                  name=name, actions=selected)
                messages.success(request, "Role preview saved.")
                return redirect("core:role_edit", business_id, saved.pk)
            except ValidationError as exc:
                error = " ".join(exc.messages)
    matrix = []
    for group, icon, module, actions in GROUPS:
        items = [(f"aes.retail.{module}.{code}", label) for code, label in actions]
        matrix.append((group, icon, items))
    return render(request, "core/role_workspace.html", {
        "entity": business, "roles": roles, "positions": positions, "position": position,
        "role": role, "matrix": matrix, "available": available, "selected": selected,
        "name": name, "templates": choices, "initial": initial, "picked": picked,
        "revision": token, "error": error, "stale": stale,
        "blocked": bool(role and set(role.actions) - available),
        "affected": next((r.uses for r in roles if r.pk == role_id), 0),
    }, status=409 if stale else 200)
