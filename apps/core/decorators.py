from django.contrib.auth.decorators import login_required, permission_required


def access_required(*perms):
    """Anonymous users go to the login page; signed-in users without the permission get a 403."""

    def decorator(view):
        return login_required(permission_required(list(perms), raise_exception=True)(view))

    return decorator


def access_any(*perms):
    """Signed-in users holding at least one of the permissions."""
    from functools import wraps

    from django.core.exceptions import PermissionDenied

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not any(request.user.has_perm(p) for p in perms):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return login_required(wrapper)

    return decorator



def personnel_or_legacy(legacy):
    """Accept only the exact route authorized by restricted personnel middleware."""
    from functools import wraps
    from django.core.exceptions import PermissionDenied

    def decorate(view):
        fallback = legacy(view)

        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not hasattr(request, "operational_access"):
                return fallback(request, *args, **kwargs)
            from apps.accounts.operational_access import ROUTES
            route = getattr(getattr(request, "resolver_match", None), "view_name", None)
            action = ROUTES.get(route)
            if action is None or action not in request.operational_access:
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapped
    return decorate
