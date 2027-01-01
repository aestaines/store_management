"""Shadow request adapter for branch-scoped page authorization."""
from apps.stores.workspace import current
from .effective_permissions import GrantDecision
from .page_route_authorization import resolve_page_route_access


def resolve_branch_request_access(request):
    """Use the resolved URL and validated workspace, never submitted scope IDs.

    This adapter intentionally requires a branch. Business-wide pages need
    their own reviewed scope adapter before activation.
    """
    actor = request.user
    if (
        not actor.is_authenticated
        or not actor.is_active
        or actor.is_superuser
        or actor.is_staff
    ):
        return GrantDecision(False, "inactive_or_platform")
    match = getattr(request, "resolver_match", None)
    if match is None:
        return GrantDecision(False, "unregistered_route")
    branch = current(request)
    if branch is None or not branch.business_entity_id:
        return GrantDecision(False, "missing_workspace")
    from apps.stores.business_workspace_entry import applies_to
    if applies_to(actor):
        from apps.stores.business_workspace_session import current_workspace
        workspace = current_workspace(actor, request.session)
        if (workspace is None or workspace.branch_id != branch.pk
                or workspace.business_id != branch.business_entity_id):
            return GrantDecision(False, "missing_workspace")
    return resolve_page_route_access(
        actor=actor, business_id=branch.business_entity_id,
        branch_id=branch.pk, route_name=match.view_name,
        slug=match.kwargs.get("slug"),
    )
