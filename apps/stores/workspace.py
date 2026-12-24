"""Per-session dashboard and setup selection. Never change the operator's POS assignment."""
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.models import BusinessEntityMembership
from apps.accounts.tenant_access import tenant_stores
from .models import Store
from .setup_scope import owned_businesses

KEY = "workspace_branch"


def choices(user):
    rows = Store.objects.filter(is_active=True, business_entity__is_active=True)
    if not user.is_superuser:
        rows = rows.filter(Q(pk__in=tenant_stores(user)) | Q(business_entity__in=owned_businesses(user)))
    return rows.select_related("business_entity").order_by("business_entity__registered_name", "name", "pk")


def primary_owner_branches(user):
    """Active branches of the current, active primary owner only."""
    rows = Store.objects.filter(is_active=True, business_entity__is_active=True)
    if not user.is_authenticated or not user.is_active or user.is_superuser:
        return rows.none()
    memberships = BusinessEntityMembership.objects.filter(
        user_id=user.pk, is_active=True, user__is_active=True,
        role=BusinessEntityMembership.Role.OWNER, business_entity__primary_owner_id=user.pk,
    )
    return rows.filter(business_entity_id__in=memberships.values("business_entity_id"))


def current(request):
    if not hasattr(request, "_workspace_branch"):
        key = getattr(request, "session", {}).get(KEY)
        if key is None and not request.user.is_superuser:
            key = request.user.store_id
        branch = choices(request.user).filter(pk=key).first() if key else None
        # Only infer a workspace when no branch was explicitly selected and
        # there is exactly one owned business with an active branch.
        if branch is None and not getattr(request, "session", {}).get(KEY):
            owner_rows = primary_owner_branches(request.user)
            businesses = list(owner_rows.order_by().values_list("business_entity_id", flat=True).distinct()[:2])
            if len(businesses) == 1:
                branch = owner_rows.select_related("business_entity").order_by("-is_default", "pk").first()
        request._workspace_branch = branch
    return request._workspace_branch


@login_required
@require_POST
def switch(request):
    value = request.POST.get("branch", "")
    if not value:
        request.session.pop(KEY, None)
    else:
        if not (value.isascii() and value.isdecimal() and len(value) <= 19 and int(value) < 2**63):
            raise Http404
        branch = choices(request.user).filter(pk=value).first()
        if not branch:
            raise Http404
        request.session[KEY] = branch.pk
        if request.user.is_superuser or not (
            tenant_stores(request.user).filter(pk=branch.pk).exists()
            or primary_owner_branches(request.user).filter(pk=branch.pk).exists()
        ):
            return redirect(reverse("stores:settings") + "?tab=branches")
    from apps.core.page_pilot_policy import pilot_enabled_for
    if pilot_enabled_for(request.user, "dashboard:index"):
        from apps.core.page_route_authorization import resolve_page_route_access
        selected = current(request)
        if selected and resolve_page_route_access(
            actor=request.user, business_id=selected.business_entity_id,
            branch_id=selected.pk, route_name="dashboard:index",
        ).granted:
            return redirect("dashboard:index")
        return redirect("accounts:profile")
    if request.user.has_perm("accounts.view_dashboard"):
        return redirect("dashboard:index")
    return redirect("accounts:profile")


@login_required
@never_cache
@require_GET
def search(request):
    q = request.GET.get("q", "").strip()[:150]
    rows = choices(request.user)
    if q:
        rows = rows.filter(Q(name__icontains=q) | Q(code__icontains=q) | Q(city__icontains=q) |
                           Q(business_entity__registered_name__icontains=q) | Q(business_entity__code__icontains=q))
    rows = list(rows[:26])
    return JsonResponse({"results": [{"id": row.pk,
                                     "business": f"{row.business_entity.registered_name} ({row.business_entity.code})",
                                     "branch": f"{row.name} ({row.code}) · {row.city}".rstrip(" ·")}
                                    for row in rows[:25]], "more": len(rows) > 25})
