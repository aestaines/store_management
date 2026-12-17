"""Read-only business identity directory; no global account mutations."""
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import render
from django.views.decorators.http import require_GET
from apps.core.decorators import access_required
from apps.core.utils import paginate
from .business_access import business_entities_for_user
from .models import BusinessEntityStaffMembership


@access_required()
@require_GET
def business_user_list(request):
    entities = business_entities_for_user(request.user)
    if not request.user.is_active or (not request.user.is_superuser and not entities.exists()):
        raise PermissionDenied
    business = request.GET.get("business", "")
    if business:
        if not business.isdecimal() or not entities.filter(pk=business).exists():
            raise PermissionDenied
        entities = entities.filter(pk=business)
    qs = BusinessEntityStaffMembership.objects.filter(business_entity__in=entities).select_related(
        "user", "business_entity").order_by("user__first_name", "user__last_name", "user__username", "pk")
    q = request.GET.get("q", "").strip()
    for term in q.split()[:8]:
        qs = qs.filter(Q(user__first_name__icontains=term) | Q(user__last_name__icontains=term) |
                       Q(user__username__icontains=term) | Q(user__email__icontains=term) |
                       Q(employee_id__icontains=term))
    page_obj, querystring = paginate(request, qs, per_page=20)
    return render(request, "accounts/business_user_list.html", {
        "page_obj": page_obj, "querystring": querystring, "q": q, "business": business,
        "entities": business_entities_for_user(request.user),
    })
