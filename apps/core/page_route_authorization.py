"""Exact route authorization, not yet installed in live middleware."""
from .effective_permissions import GrantDecision
from .models import PageRoute
from .page_registry import page_for_route
from .page_authorization import resolve_page_access


def resolve_page_route_access(*, actor, business_id, route_name, slug=None, branch_id=None):
    """Require agreement between trusted manifest and synchronized route registry.

    Callers must derive route and slug from Django's resolved URL, and tenant
    and branch from validated workspace context, never arbitrary form data.
    Object ownership and workflow restrictions remain separate checks.
    """
    definition = page_for_route(route_name, slug=slug)
    if definition is None:
        return GrantDecision(False, "unregistered_route")
    if not PageRoute.objects.filter(
        route_name=route_name, slug=slug or "", page_id=definition.key,
        page__is_active=True, page__module_id=definition.module,
    ).exists():
        return GrantDecision(False, "unsynchronized_route")
    return resolve_page_access(actor=actor, business_id=business_id,
                               page_key=definition.key, branch_id=branch_id)
