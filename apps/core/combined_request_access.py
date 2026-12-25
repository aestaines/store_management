"""Shadow authorization adapter for reviewed static branch routes.

This adapter does not replace authentication middleware,
object-level authorization or existing view permissions.
"""

from apps.stores.workspace import current

from .combined_authorization import resolve_combined_access
from .effective_permissions import GrantDecision
from .models import PageRoute
from .page_registry import page_for_route
from .route_action_registry import action_for_route


def resolve_static_request_access(request):
    """Resolve scope and action from trusted request context."""

    actor = getattr(request, "user", None)

    if not getattr(actor, "is_authenticated", False):
        return GrantDecision(False, "unauthenticated")

    if (
        not actor.is_active
        or actor.is_superuser
        or actor.is_staff
    ):
        return GrantDecision(False, "inactive_or_platform")

    match = getattr(request, "resolver_match", None)

    if match is None:
        return GrantDecision(False, "unregistered_route")

    route_name = match.view_name
    method = getattr(request, "method", None)
    slug = match.kwargs.get("slug")

    definition = page_for_route(
        route_name,
        slug=slug,
    )

    if definition is None:
        return GrantDecision(False, "unregistered_route")

    contract = action_for_route(
        route_name,
        method,
    )

    if contract is None:
        return GrantDecision(
            False,
            "unresolved_route_action",
        )

    if not PageRoute.objects.filter(
        route_name=route_name,
        slug=slug or "",
        page_id=definition.key,
        page__is_active=True,
        page__module_id=definition.module,
    ).exists():
        return GrantDecision(
            False,
            "unsynchronized_route",
        )

    branch = current(request)

    if branch is None or not branch.business_entity_id:
        return GrantDecision(False, "missing_workspace")

    return resolve_combined_access(
        actor=actor,
        business_id=branch.business_entity_id,
        branch_id=branch.pk,
        page_key=definition.key,
        module_key=contract.module,
        resource_code=contract.resource,
        action_code=contract.action,
    )
