"""Store Management reports. Only reviewed slugs resolve to action contracts."""
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from .action_registry import REPORT_ACTIONS, REPORTS, SALES_REPORTS, action_for
from .combined_authorization import resolve_combined_actions
from .models import PageRoute
from .operational_workspace import require_operational_workspace
from .page_registry import page_for_route
from .runtime_authorization import authorized_runtime_transaction

PAGES = {slug: page_for_route("reports:report", slug=slug) for slug, _ in SALES_REPORTS}
TOOLS = {"reports:index": "Review sales, refunds and payments at this branch."}


def enabled():
    return settings.ERP_BUSINESS_WORKSPACE_ENABLED and settings.ERP_STORE_REPORTS_ENABLED


def synchronized(page):
    routes = PageRoute.objects.filter(page_id=page.key, page__module_id=REPORTS, page__is_active=True)
    return set(routes.values_list("route_name", "slug")) == {("reports:report", page.slug)}


def operation(actor, scope, page, export=False):
    resource = page.slug.replace("-", "_")
    codes = ("view", "export") if export else ("view",)
    return dict(actor=actor, business_id=scope.business_id, branch_id=scope.branch_id,
                page_key=page.key, contracts=tuple(action_for(REPORTS, resource, code) for code in codes))


def available(actor, scope):
    if enabled() and scope and scope.branch_id:
        for slug, page in PAGES.items():
            if synchronized(page) and resolve_combined_actions(**operation(actor, scope, page)).granted:
                yield slug


def visible(actor, scope):
    return any(available(actor, scope))


def access(*permissions):
    from .decorators import access_any

    def decorate(view):
        legacy = access_any(*permissions)(view)
        listing = view.__name__ == "index"
        route = "reports:index" if listing else "reports:report"

        @wraps(view)
        @login_required
        def dispatch(request, *args, **kwargs):
            if not enabled():
                return legacy(request, *args, **kwargs)
            scope = current_workspace(request.user, request.session)
            if (not scope or not scope.branch_id or request.method != "GET" or args
                    or not request.resolver_match or request.resolver_match.view_name != route
                    or set(kwargs) != (set() if listing else {"slug"})):
                raise PermissionDenied
            if listing:
                # A derived directory contains no totals and grants no access of its own.
                if request.GET or require_operational_workspace(request, revision=scope.revision) != scope:
                    raise PermissionDenied
                request.report_slugs = set(available(request.user, scope))
                if not request.report_slugs:
                    raise PermissionDenied
                response = view(request)
            else:
                page = PAGES.get(kwargs["slug"])
                query = request.GET
                if (not page or any(len(query.getlist(k)) != 1 for k in query)
                        or ("export" in query and query["export"] not in {"csv", "xlsx"})):
                    raise PermissionDenied
                with authorized_runtime_transaction(**operation(request.user, scope, page, "export" in query)):
                    if not synchronized(page) or require_operational_workspace(request, revision=scope.revision) != scope:
                        raise PermissionDenied
                    request.report_workspace = scope
                    request.report_export = "export" in query or resolve_combined_actions(
                        **operation(request.user, scope, page, True)).granted
                    response = view(request, **kwargs)
            add_never_cache_headers(response)
            return response
        return dispatch
    return decorate
