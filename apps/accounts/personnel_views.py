from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from apps.core.decorators import access_required
from apps.core.utils import paginate
from .business_access import business_entities_for_user
from .models import BusinessEntityStaffMembership
from .personnel import personnel_for_user


@access_required()
def personnel_list(request):
    entities = business_entities_for_user(request.user)
    if not request.user.is_active or (not request.user.is_superuser and not entities.exists()):
        raise PermissionDenied
    entity = request.GET.get("business", "")
    if entity and (not entity.isdecimal() or not entities.filter(pk=entity).exists()):
        raise PermissionDenied
    q = request.GET.get("q", "").strip()
    role = request.GET.get("role", "")
    status = request.GET.get("status", "")
    qs = personnel_for_user(request.user, business_entity_id=int(entity) if entity else None,
                            search=q, role=role, status=status)
    page_obj, querystring = paginate(request, qs, per_page=20)
    return render(request, "accounts/personnel_list.html", {
        "page_obj": page_obj, "querystring": querystring, "entities": entities,
        "business": entity, "q": q, "role": role, "status": status,
        "roles": BusinessEntityStaffMembership._meta.get_field("role").choices,
    })
