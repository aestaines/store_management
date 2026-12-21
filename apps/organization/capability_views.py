"""Owner-only editor for explicit resource capability grants."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.accounts.business_access import business_administration_role
from apps.stores.models import BusinessEntity
from .models import JobPosition
from .capability_matrix import build_capability_matrix
from .capability_assignments import save_capability_matrix


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def editor(request, business_id, position_id):
    entity = get_object_or_404(BusinessEntity, pk=business_id, is_active=True)
    if business_administration_role(request.user, entity) != "owner":
        raise PermissionDenied
    position = get_object_or_404(JobPosition, pk=position_id, business_entity=entity, is_active=True)
    signer = signing.Signer(salt="organization.capability-matrix.v1")
    error = ""
    if request.method == "POST":
        try:
            actor_id, tenant_id, target_id, selected, editable = signer.unsign_object(request.POST.get("revision", ""))
            if (actor_id, tenant_id, target_id) != (request.user.pk, entity.pk, position.pk):
                raise PermissionDenied
            ids = {int(value) for value in request.POST.getlist("capabilities")}
            if request.POST.get("confirm") != "yes":
                raise ValidationError("Confirm the reviewed capability changes.")
            save_capability_matrix(actor=request.user, business_id=entity.pk, position_id=position.pk,
                                   capability_ids=ids, expected_selected=selected, expected_editable=editable)
        except (signing.BadSignature, ValueError, TypeError, ValidationError):
            error = "Unable to save. Reload and review the current capabilities before confirming."
        else:
            messages.success(request, "Position capability configuration saved.")
            return redirect("organization:position_capabilities", entity.pk, position.pk)
    matrix = build_capability_matrix(business_id=entity.pk, position_id=position.pk)
    actions = [action for module in matrix for resource in module["resources"] for action in resource["actions"]]
    revision = signer.sign_object([request.user.pk, entity.pk, position.pk,
                                   sorted(a["id"] for a in actions if a["selected"]),
                                   sorted(a["id"] for a in actions)], compress=True)
    return render(request, "organization/capability_editor.html", {
        "entity": entity, "position": position, "matrix": matrix, "revision": revision, "error": error,
    })
