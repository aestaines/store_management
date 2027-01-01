"""Reviewed branch dashboard with a minimal fallback outside Store Management."""
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from apps.core.page_request_access import resolve_branch_request_access
from apps.stores.workspace import current


@never_cache
@require_safe
def index(request):
    match = getattr(request, "resolver_match", None)
    if match is None or match.view_name != "dashboard:index":
        raise PermissionDenied
    if not resolve_branch_request_access(request).granted:
        raise PermissionDenied
    branch = current(request)
    if branch is None:
        raise PermissionDenied
    from apps.stores.business_workspace_entry import applies_to
    if getattr(request, "user", None) and applies_to(request.user):
        from apps.stores.business_workspace_session import current_workspace
        from .operations import branch_overview
        scope = current_workspace(request.user, request.session)
        if scope and scope.branch_id:
            return render(request, "dashboard/page_pilot.html", {
                "branch_name": branch.name, "branch_code": branch.code,
                **branch_overview(request, scope, branch),
            })
    return render(request, "dashboard/page_pilot.html", {
        "branch_name": branch.name,
        "branch_code": branch.code,
    })
