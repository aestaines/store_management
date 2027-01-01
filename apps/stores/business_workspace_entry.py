"""Opt-in business entry; context selection is not an authorization grant."""
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

ENTRY_ROUTES = frozenset({
    "stores:store_management",
    "stores:business_workspace_home",
    "stores:business_workspace_choose",
    "stores:business_workspace_select",
})


def enabled():
    return getattr(settings, "ERP_BUSINESS_WORKSPACE_ENABLED", False)


def applies_to(user):
    return (
        enabled() and user.is_authenticated and user.is_active
        and not user.is_superuser and not user.is_staff
    )


def login_destination(user):
    # Both verified OTP and password-only login use the role-aware destination.
    from apps.customers.portal_policy import portal_only
    if portal_only(user):
        return reverse("customer_portal:home")
    return reverse("stores:business_workspace_home") if applies_to(user) else None


def _require_entry(request):
    if not applies_to(request.user):
        raise PermissionDenied("Business workspace is unavailable.")


def _select(request, business_id):
    from .business_workspace_session import select_workspace
    from .workspace import KEY as BRANCH_KEY, release_session_terminal
    from .business_workspace import branches
    from apps.accounts.personnel_middleware import is_restricted_personnel

    # Auto-enter only a sole, validated personnel assignment. Clearing stays explicit.
    branch_id = None
    if is_restricted_personnel(request.user):
        eligible = list(branches(request.user, business_id).values_list("pk", flat=True)[:2])
        if len(eligible) == 1:
            branch_id = eligible[0]
    workspace = select_workspace(request.user, request.session, business_id=business_id, branch_id=branch_id)
    release_session_terminal(request)
    request.session.pop(BRANCH_KEY, None)
    if branch_id:
        request.session[BRANCH_KEY] = branch_id
    return workspace


@login_required
@never_cache
@require_GET
def home(request):
    from .business_workspace import business_context_businesses
    from .business_workspace_session import KEY, current_workspace
    from .workspace import selection_choices

    _require_entry(request)
    had_workspace = KEY in request.session
    workspace = current_workspace(request.user, request.session)
    rows = business_context_businesses(request.user)
    if workspace is None:
        if had_workspace:
            return redirect("stores:business_workspace_choose")
        eligible = list(rows[:2])
        if len(eligible) != 1:
            return redirect("stores:business_workspace_choose")
        workspace = _select(request, eligible[0].pk)
    business = rows.filter(pk=workspace.business_id).first()
    if business is None:
        raise PermissionDenied("Business workspace is unavailable.")
    from apps.sales.drawers import can_monitor
    from apps.sales.drawer_activity import access
    from apps.sales.drawer_limits import alerts
    from apps.sales.collections import notification
    from apps.sales.pickups import assignments
    from apps.sales.collection_reviews import alert
    owner = can_monitor(request.user, business)
    history = "owner" if owner else access(request.user, workspace)
    return render(request, "stores/business_workspace_home.html", {
        "show_drawers": owner,
        "show_history": history, "show_live_pos": history in ("owner", "branch"),
        "drawer_alerts": alerts(business) if owner else [],
        "review_count": alert(request.user, business, workspace, owner),
        "assigned_pickups": assignments(request.user, business, workspace),
        "pending_collections": notification(request.user, business, workspace, owner),
        "business": business,
        "selected_workspace": workspace,
        "available_branches": selection_choices(request).exists(),
        "title": "Business workspace",
    })


@login_required
@never_cache
@require_GET
def choose(request):
    from .business_workspace import business_context_businesses
    from .business_workspace_session import current_workspace

    _require_entry(request)
    return render(request, "stores/business_workspace_choose.html", {
        "businesses": business_context_businesses(request.user),
        "selected_workspace": current_workspace(request.user, request.session),
        "title": "Choose your business",
    })


@login_required
@never_cache
@csrf_protect
@require_POST
def select(request):
    _require_entry(request)
    values = request.POST.getlist("business")
    if len(values) != 1:
        raise PermissionDenied("Invalid business selection.")
    value = values[0]
    if (not value.isascii() or not value.isdecimal()
            or len(value) > 19 or not 0 < int(value) < 2**63
            or str(int(value)) != value):
        raise PermissionDenied("Invalid business selection.")
    _select(request, int(value))
    return redirect("stores:business_workspace_home")


@login_required
@never_cache
@require_GET
def store_management(request):
    from apps.core.context import app_context

    _require_entry(request)
    # Use one permission-filtered snapshot for entry, tiles and sidebar.
    context = app_context(request)
    if not context.get("strict_workspace_branch") or not context.get("store_links"):
        return redirect("stores:business_workspace_home")
    request._store_entry_context = context
    from apps.core import store_inventory
    from apps.stores.business_workspace_session import current_workspace
    from apps.inventory.views import _visible_transfers
    from apps.inventory.replenishment import ACTIVE
    from django.db.models import Q
    workspace = current_workspace(request.user, request.session)
    pending = 0
    if store_inventory.visible(request.user, workspace, "inventory:transfer_list"):
        pending = _visible_transfers(request.user, workspace).filter(
            Q(from_warehouse__store_id=workspace.branch_id) | Q(to_warehouse__store_id=workspace.branch_id),
            status__in=ACTIVE).count()
    from apps.inventory.adjustment_review import alerts
    from apps.dashboard.operations import branch_overview
    # Keep a summary for users whose position has no separate dashboard entry.
    summary = {} if context.get("store_dashboard_available") else branch_overview(
        request, workspace, context["strict_workspace_branch"])
    return render(request, "stores/store_management.html", {
        **summary,
        "title": "Store Management", "open_transfers": pending, **alerts(request.user, workspace),
    })
