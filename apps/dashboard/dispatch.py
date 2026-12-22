"""Dashboard dispatcher; URL wiring is intentionally deferred."""
from django.contrib.auth.decorators import login_required

from apps.core.page_pilot_policy import pilot_enabled_for
from . import page_pilot, views


@login_required
def index(request):
    match = getattr(request, "resolver_match", None)
    if pilot_enabled_for(request.user, getattr(match, "view_name", None)):
        return page_pilot.index(request)
    return views.index(request)
