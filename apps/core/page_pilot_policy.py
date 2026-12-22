"""Explicit opt-in for the reviewed tenant dashboard pilot.

This policy is not yet wired into middleware, navigation or URL dispatch.
The platform dashboard and all other routes retain their existing behavior.
"""
from django.conf import settings

PILOT_ROUTES = frozenset({"dashboard:index"})


def pilot_enabled_for(actor, route_name):
    return bool(
        getattr(settings, "PAGE_DASHBOARD_PILOT_ENABLED", False)
        and route_name in PILOT_ROUTES
        and getattr(actor, "is_authenticated", False)
        and actor.is_active
        and not actor.is_superuser
    )
