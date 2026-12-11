"""The one place the rest of the project writes audit entries."""
from django.db.models import Model

from apps.core.utils import client_ip

from .models import AuditLog

Action = AuditLog.Action


def snapshot(instance, fields):
    """JSON-friendly dict of the given fields of a model instance."""
    data = {}
    for name in fields:
        value = getattr(instance, name, None)
        data[name] = str(value) if isinstance(value, Model) else value
    return data


def changed_fields(old, new):
    """Return (old_subset, new_subset) containing only the keys whose value changed."""
    keys = [k for k in new if old.get(k) != new.get(k)]
    return {k: old.get(k) for k in keys}, {k: new.get(k) for k in keys}


def record(action, module, *, request=None, user=None, username="", instance=None,
           old=None, new=None, message=""):
    if user is None and request is not None:
        candidate = getattr(request, "user", None)
        if candidate is not None and candidate.is_authenticated:
            user = candidate
    if user is not None and not getattr(user, "pk", None):
        user = None
    entry = AuditLog(
        user=user,
        username=(user.get_username() if user else username)[:150],
        action=action,
        module=module,
        message=message[:500],
        old_values=old or {},
        new_values=new or {},
        ip_address=client_ip(request),
    )
    if instance is not None:
        entry.record_type = instance._meta.label
        entry.record_id = str(instance.pk) if instance.pk is not None else ""
        entry.record_repr = str(instance)[:255]
    entry.save()
    return entry
