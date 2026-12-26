"""Per-session dashboard and setup selection. Never change the operator's POS assignment."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.tenant_access import tenant_stores
from .models import Store
from .setup_scope import owned_businesses

KEY = "workspace_branch"


def choices(user):
    rows = Store.objects.filter(is_active=True, business_entity__is_active=True)
    if not user.is_superuser:
        rows = rows.filter(Q(pk__in=tenant_stores(user)) | Q(business_entity__in=owned_businesses(user)))
    return rows.select_related("business_entity").order_by("business_entity__registered_name", "name", "pk")


def selection_choices(request):
    """With business-first enabled, branch choices cannot cross the selected business."""
    from .business_workspace_entry import applies_to
    from .business_workspace_session import current_workspace
    from .business_workspace import branches
    from apps.accounts.personnel_middleware import is_restricted_personnel

    rows = choices(request.user)
    if not applies_to(request.user):
        return rows
    workspace = current_workspace(request.user, request.session)
    if workspace is None:
        return rows.none()
    if is_restricted_personnel(request.user):
        return rows.filter(pk__in=branches(request.user, workspace.business_id).values("pk"))
    return rows.filter(business_entity_id=workspace.business_id)


def current(request):
    if not hasattr(request, "_workspace_branch"):
        key = getattr(request, "session", {}).get(KEY)
        from .business_workspace_entry import applies_to
        if applies_to(request.user):
            from .business_workspace_session import current_workspace
            workspace = current_workspace(request.user, request.session)
            if workspace is None:
                request.session.pop(KEY, None)
                key = None
            elif workspace.branch_id is not None:
                key = workspace.branch_id
            request._workspace_branch = selection_choices(request).filter(pk=key).first() if key else None
        else:
            if key is None and not request.user.is_superuser:
                key = request.user.store_id
            request._workspace_branch = choices(request.user).filter(pk=key).first() if key else None
    return request._workspace_branch


@login_required
@require_POST
def switch(request):
    from .business_workspace import branches
    from .business_workspace_session import (
        KEY as OPERATIONAL_KEY, current_workspace, select_workspace,
    )
    from .business_workspace_entry import applies_to

    business_first = applies_to(request.user)
    workspace = current_workspace(request.user, request.session) if business_first else None
    if business_first and workspace is None:
        raise PermissionDenied("Choose a business before selecting a branch.")

    values = request.POST.getlist("branch")
    if len(values) > 1:
        raise Http404
    value = values[0] if values else ""
    if not value:
        if business_first:
            select_workspace(request.user, request.session, business_id=workspace.business_id)
        else:
            request.session.pop(OPERATIONAL_KEY, None)
        request.session.pop(KEY, None)
    else:
        if not (value.isascii() and value.isdecimal() and len(value) <= 19 and int(value) < 2**63):
            raise Http404
        branch = selection_choices(request).filter(pk=value).first()
        if not branch:
            raise Http404
        # Setup access does not confer operational access. Only an explicitly
        # assigned branch can establish the strict operational session.
        if branch.business_entity_id and branches(
            request.user, branch.business_entity_id,
        ).filter(pk=branch.pk).exists():
            select_workspace(
                request.user, request.session,
                business_id=branch.business_entity_id, branch_id=branch.pk,
            )
        else:
            if business_first:
                select_workspace(request.user, request.session, business_id=workspace.business_id)
            else:
                request.session.pop(OPERATIONAL_KEY, None)
        request.session[KEY] = branch.pk
        if business_first and not tenant_stores(request.user).filter(pk=branch.pk).exists():
            return redirect("stores:business_workspace_home")
        if request.user.is_superuser or not tenant_stores(request.user).filter(pk=branch.pk).exists():
            return redirect(reverse("stores:settings") + "?tab=branches")
    if business_first:
        return redirect("stores:business_workspace_home")
    from apps.core.page_pilot_policy import pilot_enabled_for
    if pilot_enabled_for(request.user, "dashboard:index"):
        from apps.core.page_route_authorization import resolve_page_route_access
        selected = current(request)
        if selected and resolve_page_route_access(
            actor=request.user, business_id=selected.business_entity_id,
            branch_id=selected.pk, route_name="dashboard:index",
        ).granted:
            return redirect("dashboard:index")
    elif request.user.has_perm("accounts.view_dashboard"):
        return redirect("dashboard:index")

    # Personnel who use reviewed pages need a workspace launcher rather than
    # being sent to a profile with no explanation after choosing a branch.
    from apps.accounts.personnel_middleware import is_restricted_personnel
    from apps.core.reviewed_branch_reads import reviewed_branch_reads
    if is_restricted_personnel(request.user) and reviewed_branch_reads():
        return redirect("accounts:my_permissions")
    return redirect("accounts:profile")


@login_required
@never_cache
@require_GET
def search(request):
    q = request.GET.get("q", "").strip()[:150]
    rows = selection_choices(request)
    if q:
        rows = rows.filter(Q(name__icontains=q) | Q(code__icontains=q) | Q(city__icontains=q) |
                           Q(business_entity__registered_name__icontains=q) | Q(business_entity__code__icontains=q))
    rows = list(rows[:26])
    return JsonResponse({"results": [{"id": row.pk,
                                     "business": f"{row.business_entity.registered_name} ({row.business_entity.code})",
                                     "branch": f"{row.name} ({row.code}) · {row.city}".rstrip(" ·")}
                                    for row in rows[:25]], "more": len(rows) > 25})
