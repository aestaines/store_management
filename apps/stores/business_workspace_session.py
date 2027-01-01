"""Validated operational session context, independent of POS assignment."""
from dataclasses import dataclass
from secrets import token_urlsafe

from django.core.exceptions import PermissionDenied

from .business_workspace import businesses, branches
from apps.core.authorization_scope import valid_scope_id

KEY = "business_workspace_v1"


@dataclass(frozen=True)
class Workspace:
    business_id: int
    branch_id: int | None
    revision: str


def _validate(actor, business_id, branch_id):
    if not valid_scope_id(business_id):
        raise PermissionDenied("Invalid business.")
    from .business_workspace_entry import enabled
    from .business_workspace import business_context_businesses

    selector = business_context_businesses if enabled() and branch_id is None else businesses
    if not selector(actor).filter(pk=business_id).exists():
        raise PermissionDenied("Business unavailable.")
    if branch_id is not None:
        if not valid_scope_id(branch_id):
            raise PermissionDenied("Invalid branch.")
        if not branches(actor, business_id).filter(pk=branch_id).exists():
            raise PermissionDenied("Branch unavailable.")


def select_workspace(actor, session, *, business_id, branch_id=None):
    """Validate before replacing context; never mutate the user's POS assignment."""
    _validate(actor, business_id, branch_id)
    revision = token_urlsafe(32)
    session[KEY] = {"business_id": business_id, "branch_id": branch_id,
                    "revision": revision, "user_id": actor.pk}
    return Workspace(business_id, branch_id, revision)


def current_workspace(actor, session):
    """Revalidate on every call; no fallback to a different tenant."""
    value = session.get(KEY)
    if not isinstance(value, dict):
        session.pop(KEY, None)
        return None
    try:
        if (
            not valid_scope_id(value["user_id"])
            or value["user_id"] != getattr(actor, "pk", None)
        ):
            raise PermissionDenied("Workspace identity changed.")
        business_id, branch_id, revision = (
            value["business_id"], value["branch_id"], value["revision"])
        if not isinstance(revision, str) or not revision:
            raise PermissionDenied("Invalid workspace revision.")
        _validate(actor, business_id, branch_id)
    except (KeyError, PermissionDenied):
        session.pop(KEY, None)
        return None
    return Workspace(business_id, branch_id, revision)


def require_workspace(actor, session, *, revision, require_branch=True):
    """Reject stale context; callers must still authorize page and record scope."""
    workspace = current_workspace(actor, session)
    if (workspace is None or workspace.revision != revision
            or (require_branch and workspace.branch_id is None)):
        raise PermissionDenied("Workspace changed or unavailable.")
    return workspace


def selected_business_id(request):
    """Constrain existing permissions to the active workspace, with no branch required."""
    from .business_workspace_entry import applies_to

    if not applies_to(request.user):
        return None
    workspace = current_workspace(request.user, request.session)
    if workspace is None:
        raise PermissionDenied("Choose a business first.")
    if any(value and value != str(workspace.business_id)
           for value in request.GET.getlist("business")):
        raise PermissionDenied("Switch businesses before opening this page.")
    return workspace.business_id
