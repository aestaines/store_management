"""Unwired tenant dashboard pilot; production index remains unchanged."""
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
    return render(request, "dashboard/page_pilot.html", {
        "branch_name": branch.name,
        "branch_code": branch.code,
    })
