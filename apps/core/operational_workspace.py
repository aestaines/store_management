"""Strict workspace scope for reviewed operational requests.

Never falls back to a primary branch or legacy store selector.
Workspace validation does not replace action authorization.
"""

from django.core.exceptions import PermissionDenied

from apps.stores.business_workspace_session import require_workspace
from apps.stores.models import Warehouse

from .authorization_scope import valid_scope_id


def require_operational_workspace(request, *, revision):
    actor = getattr(request, "user", None)
    session = getattr(request, "session", None)

    if not getattr(actor, "is_authenticated", False):
        raise PermissionDenied("Authentication required.")

    if session is None:
        raise PermissionDenied("Workspace session required.")

    if not isinstance(revision, str) or not revision:
        raise PermissionDenied("Workspace revision required.")

    return require_workspace(
        actor,
        session,
        revision=revision,
        require_branch=True,
    )


def require_business_scope(workspace, *, business_id):
    if (
        not valid_scope_id(business_id)
        or business_id != workspace.business_id
    ):
        raise PermissionDenied("Record outside selected business.")


def require_branch_scope(workspace, *, business_id, branch_id):
    require_business_scope(
        workspace,
        business_id=business_id,
    )

    if (
        not valid_scope_id(branch_id)
        or branch_id != workspace.branch_id
    ):
        raise PermissionDenied("Record outside selected branch.")


def require_workspace_warehouse(workspace, *, warehouse_id):
    if not valid_scope_id(warehouse_id):
        raise PermissionDenied("Invalid warehouse.")

    warehouse = Warehouse.objects.filter(
        pk=warehouse_id,
        is_active=True,
        store_id=workspace.branch_id,
        store__is_active=True,
        store__business_entity_id=workspace.business_id,
        store__business_entity__is_active=True,
    ).first()

    if warehouse is None:
        raise PermissionDenied("Warehouse outside selected workspace.")

    return warehouse
