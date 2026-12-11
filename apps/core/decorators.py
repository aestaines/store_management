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
