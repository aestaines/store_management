from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, OuterRef
from django.http import HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from apps.core.decorators import access_required
from apps.stores.models import Store
from .models import UserStoreAssignment
from .personnel import personnel_for_user
from .staff_readiness import staff_activation_readiness
from .business_permission_service import has_business_permission
from .staff_branch_access import assign_staff_branch, set_staff_primary_branch, deactivate_staff_branch


@access_required()
def personnel_branches(request, pk):
    if not request.user.is_active:
        raise PermissionDenied
    membership = get_object_or_404(personnel_for_user(request.user), pk=pk)
    if not has_business_permission(request.user, membership.business_entity, "staff_access.manage"):
        raise PermissionDenied
    branches = Store.objects.filter(business_entity=membership.business_entity)
    pending = (membership.lifecycle_status == "pending" and not membership.is_active
               and not membership.user.is_active and not membership.user.has_usable_password())
    active = (membership.lifecycle_status == "active" and membership.is_active and membership.user.is_active) or pending
    if request.method == "POST":
        branch_id = request.POST.get("branch", "")
        if not branch_id.isdecimal():
            raise PermissionDenied
        branch = get_object_or_404(branches, pk=branch_id)
        action = request.POST.get("action")
        operations = {"assign": assign_staff_branch, "primary": set_staff_primary_branch,
                      "remove": deactivate_staff_branch}
        if action not in operations:
            raise PermissionDenied
        if action != "remove" and not active:
            raise PermissionDenied
        try:
            operations[action](actor=request.user, business_entity=membership.business_entity,
                               user=membership.user, store=branch)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Branch assignment updated.")
        return redirect("accounts:personnel_branches", pk=pk)
    if request.method != "GET":
        return HttpResponseNotAllowed(["GET", "POST"])
    branches = branches.annotate(assigned=Exists(UserStoreAssignment.objects.filter(
        user=membership.user, store_id=OuterRef("pk"), is_active=True,
    ))).order_by("name", "pk")
    return render(request, "accounts/personnel_branches.html", {
        "membership": membership, "branches": branches, "can_assign": active, "pending": pending,
        "readiness": staff_activation_readiness(actor=request.user, membership=membership) if membership.lifecycle_status == "pending" else None,
    })
