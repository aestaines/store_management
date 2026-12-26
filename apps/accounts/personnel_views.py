from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.urls import reverse
from .staff_branch_access import assign_staff_branch
from django.db import transaction
from django.db.models import Exists, OuterRef, Subquery
from apps.organization.models import JobPosition, PersonnelPositionAssignment
from .models import PersonnelPhoto, PersonnelInvitation
from django.utils import timezone
from .personnel_photos import update_photo
from apps.core.decorators import access_required
from apps.core.utils import listing_pagination
from .business_access import business_administration_role, business_entities_for_user
from .staff_permissions import editable_override_codes
from .models import BusinessEntityStaffMembership
from .personnel import personnel_for_user
from .business_permission_service import has_business_permission
from .personnel_forms import personnel_manageable_entities


@access_required()
def personnel_list(request):
    from .business_user_scope import business_user_scope
    entities, selected = business_user_scope(request)
    if not request.user.is_active or (not request.user.is_superuser and not entities.exists()):
        raise PermissionDenied
    entity = str(selected.pk) if selected else request.GET.get("business", "")
    if entity and (not entity.isdecimal() or not entities.filter(pk=entity).exists()):
        raise PermissionDenied
    q = request.GET.get("q", "").strip()
    positions = JobPosition.objects.filter(business_entity__in=entities, is_active=True)
    if entity:
        positions = positions.filter(business_entity_id=entity)
    position = request.GET.get("position", "")
    current = PersonnelPositionAssignment.objects.filter(
        membership_id=OuterRef("pk"), ended_at__isnull=True,
        position__business_entity_id=OuterRef("business_entity_id"), position__is_active=True,
    )
    status = request.GET.get("status", "")
    qs = personnel_for_user(request.user, business_entity_id=int(entity) if entity else None,
                            search=q, status=status)
    if position:
        if not position.isdecimal() or len(position) > 19 or not positions.filter(pk=position).exists():
            raise PermissionDenied
        qs = qs.filter(Exists(current.filter(position_id=position)))
    qs = qs.annotate(position_title=Subquery(current.values("position__title")[:1]))
    qs = qs.annotate(has_photo=Exists(PersonnelPhoto.objects.filter(membership_id=OuterRef("pk"))))
    qs = qs.annotate(invited=Exists(PersonnelInvitation.objects.filter(membership_id=OuterRef("pk"), expires_at__gt=timezone.now())),
                     invitation_expired=Exists(PersonnelInvitation.objects.filter(membership_id=OuterRef("pk"), expires_at__lte=timezone.now())))
    pagination = listing_pagination(request, qs)
    page_obj = pagination['page_obj']
    rows = list(page_obj.object_list)
    permissions = {}
    for membership in rows:
        if membership.business_entity_id not in permissions:
            permissions[membership.business_entity_id] = (
                has_business_permission(request.user, membership.business_entity, "personnel.manage"),
                has_business_permission(request.user, membership.business_entity, "staff_access.manage"),
            )
        membership.can_edit, membership.can_manage_branches = permissions[membership.business_entity_id]
        membership.can_manage_permissions = (membership.lifecycle_status in ("pending", "active") and bool(editable_override_codes(request.user, membership.business_entity)))
        membership.can_manage_access_exceptions = (
            not request.user.is_superuser and not request.user.is_staff
            and request.user.pk == membership.business_entity.primary_owner_id
            and business_administration_role(request.user, membership.business_entity) == "owner"
            and membership.restricted_login and membership.is_active
            and membership.lifecycle_status == "active" and membership.user.is_active
            and not membership.user.is_staff and not membership.user.is_superuser
        )
    page_obj.object_list = rows
    manageable = personnel_manageable_entities(request.user)
    if entity:
        manageable = manageable.filter(pk=entity)
    return render(request, "accounts/personnel_list.html", {
        "can_add_personnel": manageable.exists(),
        "can_bulk": any(has_business_permission(request.user, e, "staff_access.manage") for e in manageable),
        **pagination, "entities": entities, "selected_business": selected,
        "business": entity, "q": q, "position": position, "status": status,
        "positions": positions.select_related("business_entity").order_by("title", "pk"),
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
    if not personnel_manageable_entities(request.user).exists():
        raise PermissionDenied
    selected = request.GET.get("business", "")
    back = reverse("accounts:personnel_list")
    form = PersonnelProvisionForm(request.POST if request.method == "POST" else None,
                                  files=request.FILES if request.method == "POST" else None, actor=request.user, selected=selected)
    if selected:
        back += f"?business={int(selected)}"
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                data = dict(form.cleaned_data)
                photo = data.pop("photo", None)
                branch = data.pop("primary_branch", None)
                membership = provision_staff_account(actor=request.user, role=BusinessEntityStaffMembership.PERSONNEL, **data)
                if branch:
                    assign_staff_branch(actor=request.user, business_entity=membership.business_entity,
                                        user=membership.user, store=branch, make_primary=True)
                if photo is not None:
                    update_photo(actor=request.user, membership=membership, content=photo)
        except ValidationError as exc:
            form.add_error(None, ValidationError(exc.messages))
        else:
            messages.success(request, "Pending personnel account created. Sign-in is not enabled.")
            return redirect(back)
    return render(request, "accounts/personnel_create.html", {"form": form, "back": back})


@access_required()
def personnel_edit(request, pk):
    from django.contrib import messages
    from django.core.exceptions import ValidationError
    from django.shortcuts import get_object_or_404, redirect
    from .personnel_forms import PersonnelEditForm
    from .personnel_edit import change_employee_id

    if not request.user.is_active:
        raise PermissionDenied
    membership = get_object_or_404(personnel_for_user(request.user), pk=pk)
    if not has_business_permission(request.user, membership.business_entity, "personnel.manage"):
        raise PermissionDenied
    if request.method not in ("GET", "POST"):
        from django.http import HttpResponseNotAllowed
        return HttpResponseNotAllowed(["GET", "POST"])
    form = PersonnelEditForm(request.POST if request.method == "POST" else None,
                             files=request.FILES if request.method == "POST" else None,
                             initial={"employee_id": membership.employee_id})
    if request.method == "POST" and form.is_valid():
        if request.POST.get("role") not in (None, "", membership.role):
            raise PermissionDenied
        try:
            with transaction.atomic():
                change_employee_id(actor=request.user, business_entity=membership.business_entity,
                                   user=membership.user, employee_id=form.cleaned_data["employee_id"])
                update_photo(actor=request.user, membership=membership, content=form.cleaned_data.get("photo"),
                             remove=form.cleaned_data.get("remove_photo", False))
        except ValidationError as exc:
            form.add_error(None, ValidationError(exc.messages))
        else:
            messages.success(request, "Personnel updated.")
            return redirect("accounts:personnel_list")
    membership.can_manage_permissions = (
        membership.lifecycle_status in ("pending", "active")
        and bool(editable_override_codes(request.user, membership.business_entity))
    )
    return render(request, "accounts/personnel_edit.html", {"form": form, "membership": membership, "has_photo": PersonnelPhoto.objects.filter(membership=membership).exists()})


@access_required()
def personnel_photo(request, pk):
    from django.shortcuts import get_object_or_404
    from django.http import HttpResponse, HttpResponseNotAllowed
    if not request.user.is_active:
        raise PermissionDenied
    if request.method not in ("GET", "HEAD"):
        return HttpResponseNotAllowed(["GET", "HEAD"])
    membership = get_object_or_404(personnel_for_user(request.user), pk=pk)
    photo = get_object_or_404(PersonnelPhoto, membership=membership)
    response = HttpResponse(bytes(photo.content), content_type="image/jpeg")
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
