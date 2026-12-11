from django.contrib.auth.models import Group, Permission
from django.contrib.sessions.models import Session
from django.utils import timezone

from apps.audit_logs import services as audit

from . import roles
from .models import UserSession

USER_AUDIT_FIELDS = ["username", "first_name", "last_name", "email", "phone", "store", "role", "is_active"]


def user_snapshot(user):
    return {
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
        "phone": user.phone,
        "store": str(user.store) if user.store_id else "",
        "role": user.role_name,
        "is_active": user.is_active,
    }


def apply_role(user, role_name):
    """Give the user exactly one role. Super Administrator also sets the superuser flags."""
    group, _ = Group.objects.get_or_create(name=role_name)
    is_super = role_name == roles.SUPER_ADMIN
    user.is_superuser = is_super
    user.is_staff = is_super
    user.save(update_fields=["is_superuser", "is_staff"])
    user.groups.set([group])


def terminate_sessions(user, keep_key=None):
    """Sign the user out everywhere (optionally keeping one session)."""
    tracked = UserSession.objects.filter(user=user)
    if keep_key:
        tracked = tracked.exclude(session_key=keep_key)
    keys = list(tracked.values_list("session_key", flat=True))
    Session.objects.filter(session_key__in=keys).delete()
    tracked.delete()


def active_sessions(user):
    """The user's tracked sessions that are still valid; stale rows are cleaned up."""
    tracked = list(UserSession.objects.filter(user=user))
    alive = set(
        Session.objects.filter(
            session_key__in=[s.session_key for s in tracked], expire_date__gt=timezone.now()
        ).values_list("session_key", flat=True)
    )
    stale = [s.pk for s in tracked if s.session_key not in alive]
    if stale:
        UserSession.objects.filter(pk__in=stale).delete()
    return [s for s in tracked if s.session_key in alive]


def role_permission_codes(group):
    return sorted(group.permissions.filter(content_type__app_label="accounts").values_list("codename", flat=True))


def update_role_permissions(group, permissions, *, request):
    old = role_permission_codes(group)
    group.permissions.set(permissions)
    new = role_permission_codes(group)
    if old != new:
        audit.record(
            audit.Action.PERMISSION_CHANGE, "accounts", request=request, instance=group,
            old={"permissions": old}, new={"permissions": new},
            message=f"Permissions changed for role '{group.name}'",
        )
    return old, new


def module_permissions():
    return Permission.objects.filter(
        content_type__app_label="accounts", content_type__model="access"
    ).order_by("name")
