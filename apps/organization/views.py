from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render, get_object_or_404
from django.views.decorators.http import require_GET
from django.core.paginator import Paginator
from apps.accounts.business_access import business_entities_for_user
from apps.accounts.business_permission_service import has_business_permission
from .models import OrganizationUnitType, OrganizationUnit, JobPosition


def authorized_businesses(user):
    return [entity for entity in business_entities_for_user(user).order_by("registered_name", "pk")
            if has_business_permission(user, entity, "personnel.manage")]


@login_required
@require_GET
def index(request):
    businesses = authorized_businesses(request.user)
    if not businesses:
        raise PermissionDenied
    return render(request, "organization/index.html", {"businesses": businesses})


@login_required
@require_GET
def overview(request, business_id):
    businesses = authorized_businesses(request.user)
    entity = next((item for item in businesses if item.pk == business_id), None)
    if entity is None:
        raise PermissionDenied
    tab = request.GET.get("tab", "units")
    models = {"units": (OrganizationUnit, "name"), "types": (OrganizationUnitType, "name"), "positions": (JobPosition, "title")}
    if tab not in models:
        tab = "units"
    model, field = models[tab]
    rows = model.objects.filter(business_entity=entity)
    query = request.GET.get("q", "").strip()[:150]
    if query:
        rows = rows.filter(**{field+"__icontains": query})
    if tab == "units":
        rows = rows.select_related("parent", "unit_type")
    page = Paginator(rows.order_by(field, "pk"), 25).get_page(request.GET.get("page"))
    return render(request, "organization/overview.html", {"entity": entity, "tab": tab, "page_obj": page, "q": query})
