from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from apps.core.decorators import access_required
from .personnel import personnel_for_user
from .business_permission_service import has_business_permission
from .personnel_lifecycle import deactivate_personnel, reopen_personnel


@access_required()
@require_http_methods(["GET", "POST"])
def manage(request, pk):
    member = get_object_or_404(personnel_for_user(request.user), pk=pk)
    if not has_business_permission(request.user, member.business_entity, "staff_access.manage"):
        raise PermissionDenied
    if not member.restricted_login or member.lifecycle_status not in ("active", "inactive"):
        raise PermissionDenied
    if request.method == "POST":
        query = request.GET.copy()
        for key in list(query):
            if key not in ("q", "business", "role", "status", "page", "per_page"):
                del query[key]
        destination = reverse("accounts:personnel_list")
        if query:
            destination += "?" + query.urlencode()
        action = request.POST.get("action")
        try:
            if action == "deactivate":
                deactivate_personnel(actor=request.user, membership=member)
                messages.success(request, "Personnel deactivated. Login and branch access revoked.")
            elif action == "reopen":
                reopen_personnel(actor=request.user, membership=member)
                messages.success(request, "Personnel reopened as Pending. Review branches and activate securely.")
            else:
                raise ValidationError("Invalid lifecycle action.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect(destination)
    return render(request, "accounts/personnel_lifecycle.html", {"member": member})
