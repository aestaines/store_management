"""Business selection for the three Business Users tabs."""
from django.core.exceptions import PermissionDenied

from apps.stores.business_workspace_session import selected_business_id
from .business_access import business_entities_for_user


def business_user_scope(request):
    entities = business_entities_for_user(request.user)
    business_id = selected_business_id(request)
    if business_id is None:
        return entities, None
    entities = entities.filter(pk=business_id)
    selected = entities.first()
    if selected is None:
        raise PermissionDenied
    return entities, selected
