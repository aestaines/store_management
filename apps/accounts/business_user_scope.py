"""Business selection for the three Business Users tabs."""
from django.core.exceptions import PermissionDenied

from apps.stores.business_workspace_entry import applies_to
from apps.stores.business_workspace_session import current_workspace
from .business_access import business_entities_for_user


def business_user_scope(request):
    entities = business_entities_for_user(request.user)
    if not applies_to(request.user):
        return entities, None

    workspace = current_workspace(request.user, request.session)
    if workspace is None:
        raise PermissionDenied("Choose a business first.")
    if any(value and value != str(workspace.business_id)
           for value in request.GET.getlist("business")):
        raise PermissionDenied("Switch businesses before opening this page.")
    entities = entities.filter(pk=workspace.business_id)
    selected = entities.first()
    if selected is None:
        raise PermissionDenied
    return entities, selected
