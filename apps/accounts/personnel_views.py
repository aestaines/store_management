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


@access_required()
def personnel_create(request):
    from django.core.exceptions import ValidationError
    from django.contrib import messages
    from django.shortcuts import redirect
    from .personnel_forms import PersonnelProvisionForm
    from .staff_onboarding import provision_staff_account

    entities = business_entities_for_user(request.user)
    if not request.user.is_active or (not request.user.is_superuser and not entities.exists()):
        raise PermissionDenied
    form = PersonnelProvisionForm(request.POST if request.method == "POST" else None,
                                  actor=request.user)
    if request.method == "POST" and form.is_valid():
        try:
            provision_staff_account(actor=request.user, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Pending personnel account created. Sign-in is not enabled.")
            return redirect("accounts:personnel_list")
    return render(request, "accounts/personnel_create.html", {"form": form})
