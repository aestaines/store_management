"""Temporary fail-closed boundary for newly activated personnel."""
from django.core.exceptions import PermissionDenied
from .models import BusinessEntityStaffMembership

ALLOWED_VIEWS = frozenset({
    "accounts:profile", "accounts:logout", "accounts:password_change",
    "accounts:sessions", "accounts:session_revoke", "accounts:session_revoke_others",
})


def is_restricted_personnel(user):
    return user.is_authenticated and BusinessEntityStaffMembership.objects.filter(
        user_id=user.pk, restricted_login=True,
    ).exists()


class RestrictedPersonnelMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not is_restricted_personnel(request.user):
            return None
        memberships = BusinessEntityStaffMembership.objects.filter(user_id=request.user.pk)
        if (not request.user.is_active or memberships.count() != 1
                or not memberships.filter(restricted_login=True, is_active=True,
                    lifecycle_status="active", business_entity__is_active=True).exists()):
            raise PermissionDenied
        if request.resolver_match.view_name not in ALLOWED_VIEWS:
            raise PermissionDenied
        return None
