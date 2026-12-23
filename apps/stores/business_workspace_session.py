"""Shadow session context. No live routes use this module yet."""
from dataclasses import dataclass
from secrets import token_urlsafe

from django.core.exceptions import PermissionDenied

from .business_workspace import businesses, branches

KEY = "business_workspace_v1"


@dataclass(frozen=True)
class Workspace:
    business_id: int
    branch_id: int | None
    revision: str


def _validate(actor, business_id, branch_id):
    if type(business_id) is not int or not 0 < business_id < 2**63:
        raise PermissionDenied("Invalid business.")
    if not businesses(actor).filter(pk=business_id).exists():
        raise PermissionDenied("Business unavailable.")
    if branch_id is not None:
        if type(branch_id) is not int or not 0 < branch_id < 2**63:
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
        return None
    try:
        if value["user_id"] != actor.pk:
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
