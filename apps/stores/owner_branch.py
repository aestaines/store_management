"""Owner opt-in to branch operations. A workspace switch alone never grants access."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from apps.accounts.business_access import business_administration_role
from apps.accounts.models import BusinessEntityMembership, UserStoreAssignment
from apps.audit_logs import services as audit
from .business_workspace_session import require_workspace, select_workspace
from .models import BusinessEntity, OwnerOperatingBranch, Store


def primary_for_business(user_id, business_id):
    """Keep the legacy primary for staff and businesses without an owner preference."""
    if not user_id or not business_id:
        return None
    assignments = UserStoreAssignment.objects.filter(
        user_id=user_id, user__is_active=True, is_active=True, store__is_active=True,
        store__business_entity_id=business_id, store__business_entity__is_active=True,
    )
    preference = OwnerOperatingBranch.objects.filter(
        business_id=business_id, business__primary_owner_id=user_id, assignment__user_id=user_id,
    ).values_list("assignment_id", flat=True).first()
    if preference:
        if not BusinessEntityMembership.objects.filter(
            user_id=user_id, business_entity_id=business_id, role=BusinessEntityMembership.Role.OWNER,
            is_active=True,
        ).exists():
            return None
        assignments = assignments.filter(pk=preference)
    else:
        from django.db.models import F
        assignments = assignments.filter(store_id=F("user__store_id"))
    return assignments.values_list("store_id", flat=True).first()


def owner_options(request, business):
    if business_administration_role(request.user, business) != "owner":
        return {}
    return {
        "owner_branches": business.stores.filter(is_active=True).order_by("name", "pk"),
        "owner_primary_id": primary_for_business(request.user.pk, business.pk),
    }


@login_required
@require_POST
@csrf_protect
@transaction.atomic
def activate(request):
    from .business_workspace_entry import applies_to
    from .workspace import KEY

    if not applies_to(request.user) or any(
        len(request.POST.getlist(k)) != 1 for k in ("branch", "revision")
    ):
        raise PermissionDenied
    scope = require_workspace(request.user, request.session, revision=request.POST["revision"],
                              require_branch=False)
    raw = request.POST["branch"]
    if not (raw.isascii() and raw.isdecimal() and len(raw) <= 19 and 0 < int(raw) < 2**63):
        raise PermissionDenied
    business = BusinessEntity.objects.select_for_update().filter(
        pk=scope.business_id, is_active=True, primary_owner_id=request.user.pk,
    ).first()
    if not business or business_administration_role(request.user, business) != "owner":
        raise PermissionDenied
    store = Store.objects.select_for_update().filter(
        pk=int(raw), business_entity=business, is_active=True,
    ).first()
    if not store:
        raise PermissionDenied

    previous = primary_for_business(request.user.pk, business.pk)
    # Do not change User.store, even if this is the owner's first assignment.
    assignment, created = UserStoreAssignment.objects.select_for_update().get_or_create(
        user=request.user, store=store,
    )
    was_active = not created and assignment.is_active
    if not assignment.is_active:
        assignment.is_active = True
        assignment.save(update_fields=["is_active", "updated_at"])
    OwnerOperatingBranch.objects.update_or_create(business=business, defaults={"assignment": assignment})
    audit.record(audit.Action.CONFIG, "stores", request=request, instance=business,
                 old={"primary": previous, "assigned": was_active},
                 new={"primary": store.pk, "assigned": True, "owner": request.user.pk},
                 message="Owner selected a business operating branch.")
    select_workspace(request.user, request.session, business_id=business.pk, branch_id=store.pk)
    request.session[KEY] = store.pk
    return redirect("stores:business_workspace_home")
