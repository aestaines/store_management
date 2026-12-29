from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import render, get_object_or_404, redirect
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django import forms
from django.contrib import messages
from django.db.models import Count, Exists, OuterRef, Q
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.core.paginator import Paginator
from apps.accounts.models import PersonnelPhoto
from django.urls import reverse
from . import services
from apps.core.utils import listing_pagination
from apps.accounts.business_access import business_administration_role, business_entities_for_user
from apps.accounts.business_permission_service import has_business_permission
from .models import OrganizationUnitType, OrganizationUnit, JobPosition, PersonnelPositionAssignment


from apps.accounts.staff_permissions import editable_override_codes


def authorized_businesses(user):
    return [entity for entity in business_entities_for_user(user).order_by("registered_name", "pk")
            if has_business_permission(user, entity, "personnel.manage")]


@login_required
@require_GET
def index(request):
    from apps.stores.business_workspace_session import selected_business_id
    selected = selected_business_id(request)
    businesses = authorized_businesses(request.user)
    if selected is not None:
        businesses = [entity for entity in businesses if entity.pk == selected]
    if not businesses:
        raise PermissionDenied
    q = request.GET.get("q", "").strip()[:150]
    if q:
        businesses = [entity for entity in businesses
                      if q.casefold() in entity.registered_name.casefold()
                      or q.casefold() in entity.code.casefold()]
    return render(request, "organization/index.html", {
        **listing_pagination(request, businesses), "q": q,
    })


@login_required
@require_GET
def overview(request, business_id):
    businesses = authorized_businesses(request.user)
    entity = next((item for item in businesses if item.pk == business_id), None)
    if entity is None:
        raise PermissionDenied
    tab = request.GET.get("tab", "units")
    models = {"units": (OrganizationUnit, "name"), "types": (OrganizationUnitType, "name"), "positions": (JobPosition, "title")}
    if tab == "personnel":
        return personnel(request, business_id)
    if tab not in models:
        tab = "units"
    model, field = models[tab]
    from apps.core.lifecycle import annotate_usage
    rows = annotate_usage(model.objects.filter(business_entity=entity))
    query = request.GET.get("q", "").strip()[:150]
    if query:
        rows = rows.filter(**{field+"__icontains": query})
    status = request.GET.get("status", "")
    if status in ("active", "inactive"):
        rows = rows.filter(is_active=status == "active")
    if tab == "units":
        rows = rows.select_related("parent", "unit_type")
    if tab == "positions":
        current = Q(personnelpositionassignment__ended_at__isnull=True,
                    personnelpositionassignment__membership__business_entity=entity)
        local = Q(personnelpositionassignment__unit__isnull=True) | Q(
            personnelpositionassignment__unit__business_entity=entity)
        rows = rows.annotate(personnel_count=Count(
            "personnelpositionassignment__membership", filter=current & local, distinct=True))
    pagination = listing_pagination(request, rows.order_by(field, "pk"))
    return render(request, "organization/overview.html", {
        "entity": entity, "tab": tab, **pagination, "q": query, "status": status,
        "can_edit_resource_capabilities": tab == "positions" and business_administration_role(request.user, entity) == "owner",
        "can_plan_roles": tab == "positions" and business_administration_role(request.user, entity) in ("owner", "administrator") and bool(editable_override_codes(request.user, entity)),
    })


def _scope(request, business_id):
    entity = next((item for item in authorized_businesses(request.user) if item.pk == business_id), None)
    if entity is None:
        raise PermissionDenied
    return entity


def _return(entity, tab):
    return redirect(reverse("organization:overview", args=[entity.pk]) + "?tab=" + tab)


@login_required
@require_http_methods(["GET", "POST"])
def metadata_form(request, business_id, tab, object_id=None):
    entity = _scope(request, business_id)
    model = {"units": OrganizationUnit, "types": OrganizationUnitType, "positions": JobPosition}.get(tab)
    if model is None:
        raise PermissionDenied
    item = get_object_or_404(model, pk=object_id, business_entity=entity) if object_id is not None else None
    fields = {"name": forms.CharField(max_length=60 if tab == "types" else 150)}
    if tab != "types":
        fields["code"] = forms.SlugField(max_length=50)
    if tab == "units":
        fields["unit_type"] = forms.ModelChoiceField(queryset=OrganizationUnitType.objects.filter(business_entity=entity, is_active=True))
        fields["parent"] = forms.ModelChoiceField(queryset=OrganizationUnit.objects.filter(business_entity=entity, is_active=True).exclude(pk=object_id), required=False)
    initial = {}
    if item:
        initial = {"name": item.title if tab == "positions" else item.name}
        if tab != "types":
            initial["code"] = item.code
        if tab == "units":
            initial.update(unit_type=item.unit_type_id, parent=item.parent_id)
    form = type("MetadataForm", (forms.Form,), fields)(request.POST if request.method == "POST" else None, initial=initial)
    for field in form.fields.values():
        field.widget.attrs["class"] = "form-select" if isinstance(field, forms.ModelChoiceField) else "form-control"
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        args = dict(actor=request.user, business_entity=entity)
        try:
            if tab == "units":
                services.save_unit(**args, code=data["code"], name=data["name"], unit_type_id=data["unit_type"].pk,
                                   parent_id=data["parent"].pk if data["parent"] else None, unit_id=object_id)
            elif item:
                services.edit_metadata(**args, kind=tab, object_id=object_id, name=data["name"], code=data.get("code"))
            elif tab == "types":
                services.create_unit_type(**args, name=data["name"])
            else:
                services.create_position(**args, code=data["code"], title=data["name"])
        except ValidationError as exc:
            form.add_error(None, ValidationError(exc.messages))
        else:
            messages.success(request, "Organization record saved.")
            return _return(entity, tab)
    return render(request, "organization/form.html", {"entity": entity, "tab": tab, "form": form, "item": item})


@login_required
@require_POST
def metadata_status(request, business_id, tab, object_id):
    entity = _scope(request, business_id)
    kind = {"units": "unit", "types": "unit_type", "positions": "position"}.get(tab)
    status = request.POST.get("status")
    if kind is None or status not in ("active", "inactive"):
        raise PermissionDenied
    try:
        services.set_organization_status(actor=request.user, business_entity=entity, kind=kind,
                                         object_id=object_id, is_active=status == "active")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        messages.success(request, "Organization status updated.")
    return _return(entity, tab)


@login_required
@require_GET
def personnel(request, business_id):
    from apps.accounts.models import BusinessEntityStaffMembership
    from django.db.models import Q
    entity = _scope(request, business_id)
    q = request.GET.get("q", "").strip()[:150]
    rows = BusinessEntityStaffMembership.objects.filter(business_entity=entity).select_related("user").annotate(has_photo=Exists(PersonnelPhoto.objects.filter(membership_id=OuterRef("pk"))))
    if q:
        rows = rows.filter(Q(employee_id__icontains=q) | Q(user__username__icontains=q) |
                           Q(user__first_name__icontains=q) | Q(user__last_name__icontains=q))
    status = request.GET.get("status", "")
    if status in ("active", "pending", "inactive"):
        rows = rows.filter(lifecycle_status=status)
    pagination = listing_pagination(request, rows.order_by("user__last_name", "user__first_name", "pk"))
    return render(request, "organization/overview.html", {"tab": "personnel", "entity": entity, "status": status, **pagination, "q": q})


@login_required
@require_http_methods(["GET", "POST"])
def appointment(request, business_id, membership_id):
    from apps.accounts.models import BusinessEntityStaffMembership
    entity = _scope(request, business_id)
    member = get_object_or_404(BusinessEntityStaffMembership.objects.select_related("user"), pk=membership_id, business_entity=entity)
    history = services.assignment_history(actor=request.user, business_entity=entity, membership_id=member.pk, kind="position").select_related("position", "unit")
    current = list(history.filter(ended_at__isnull=True)[:2])
    eligible = member.lifecycle_status in ("pending", "active") and len(current) <= 1

    class CodedChoice(forms.ModelChoiceField):
        def label_from_instance(self, obj):
            return f"{obj} · {obj.code}"

    class AppointmentForm(forms.Form):
        position = CodedChoice(
            label="Job position", empty_label="Select a job position",
            queryset=JobPosition.objects.filter(business_entity=entity, is_active=True).order_by("title", "code"),
            widget=forms.Select(attrs={"class": "form-select"}),
        )
        unit = CodedChoice(
            label="Organization unit", required=False, empty_label="No unit assigned",
            queryset=OrganizationUnit.objects.filter(business_entity=entity, is_active=True).order_by("name", "code"),
            widget=forms.Select(attrs={"class": "form-select"}),
        )
        expected = forms.IntegerField(required=False, widget=forms.HiddenInput)

    initial = {}
    if current:
        initial.update(expected=current[0].pk, position=current[0].position_id, unit=current[0].unit_id)
    form = AppointmentForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST":
        if not eligible:
            raise PermissionDenied
        if form.is_valid():
            data = form.cleaned_data
            args = dict(actor=request.user, business_entity=entity, membership_id=member.pk,
                        position_id=data["position"].pk, unit_id=data["unit"].pk if data["unit"] else None)
            try:
                if data["expected"] is not None:
                    services.replace_position(**args, expected_assignment_id=data["expected"])
                else:
                    services.assign_position(**args)
            except ValidationError as exc:
                form.add_error(None, ValidationError(exc.messages))
            else:
                messages.success(request, "Official position saved.")
                return redirect("organization:appointment", business_id=entity.pk, membership_id=member.pk)

    # Filter the display only. Replacement always checks the actual current appointment.
    q = request.GET.get("q", "").strip()[:150]
    status = request.GET.get("status", "")
    if q:
        history = history.filter(Q(position__title__icontains=q) | Q(position__code__icontains=q)
                                 | Q(unit__name__icontains=q) | Q(unit__code__icontains=q))
    if status in ("current", "ended"):
        history = history.filter(ended_at__isnull=status == "current")
    return render(request, "organization/appointment.html", {
        "entity": entity, "member": member, "form": form, "eligible": eligible,
        "current": current[0] if len(current) == 1 else None, "q": q, "status": status,
        **listing_pagination(request, history),
    })


@login_required
@require_http_methods(["GET", "POST"])
def reporting(request, business_id, membership_id):
    from apps.accounts.models import BusinessEntityStaffMembership
    entity = _scope(request, business_id)
    member = get_object_or_404(BusinessEntityStaffMembership.objects.select_related("user"), pk=membership_id, business_entity=entity)
    history = services.assignment_history(actor=request.user, business_entity=entity, membership_id=member.pk, kind="reporting").select_related("supervisor__user")
    eligible = member.lifecycle_status in ("pending", "active")
    class SupervisorChoice(forms.ModelChoiceField):
        def label_from_instance(self, obj):
            return f"{obj.user.get_full_name() or obj.user.username} — {obj.employee_id}"
    class SupervisorForm(forms.Form):
        supervisor = SupervisorChoice(queryset=BusinessEntityStaffMembership.objects.filter(
            business_entity=entity, lifecycle_status__in=["pending", "active"]).exclude(pk=member.pk).select_related("user"),
            widget=forms.Select(attrs={"class":"form-select"}))
        is_primary = forms.BooleanField(required=False, label="Primary supervisor")
    form = SupervisorForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        if not eligible:
            raise PermissionDenied
        action = request.POST.get("action")
        try:
            if action == "add":
                if not form.is_valid():
                    return render(request, "organization/reporting.html", {"entity":entity,"member":member,"history":history,"form":form,"eligible":eligible})
                services.set_supervisor(actor=request.user, business_entity=entity, membership_id=member.pk,
                    supervisor_id=form.cleaned_data["supervisor"].pk, is_primary=form.cleaned_data["is_primary"])
            elif action in ("end", "primary"):
                link = get_object_or_404(history.filter(ended_at__isnull=True), pk=request.POST.get("link_id") if (request.POST.get("link_id") or "").isascii() and (request.POST.get("link_id") or "").isdigit() and len(request.POST.get("link_id")) <= 18 else None)
                operation = services.end_assignment if action == "end" else services.designate_primary
                operation(actor=request.user, business_entity=entity, assignment_id=link.pk, kind="reporting")
            else:
                raise PermissionDenied
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Reporting relationship updated.")
        return redirect("organization:reporting", business_id=entity.pk, membership_id=member.pk)
    return render(request, "organization/reporting.html", {"entity":entity,"member":member,"history":history,"form":form,"eligible":eligible})


@login_required
@require_GET
@never_cache
def supervisor_options(request, business_id, membership_id):
    from apps.accounts.models import BusinessEntityStaffMembership
    entity = _scope(request, business_id)
    member = get_object_or_404(BusinessEntityStaffMembership, pk=membership_id, business_entity=entity)
    rows = BusinessEntityStaffMembership.objects.filter(business_entity=entity,
        lifecycle_status__in=["pending", "active"]).exclude(pk=member.pk).select_related("user")
    for term in request.GET.get("q", "")[:200].split()[:8]:
        rows = rows.filter(Q(user__first_name__icontains=term) | Q(user__last_name__icontains=term) |
                           Q(user__username__icontains=term) | Q(employee_id__icontains=term) | Q(user__email__icontains=term))
    rows = rows.annotate(has_photo=Exists(PersonnelPhoto.objects.filter(membership_id=OuterRef("pk"))))
    page = Paginator(rows.order_by("user__first_name","user__last_name","pk"),20).get_page(request.GET.get("page"))
    return JsonResponse({"results":[{"id":m.pk,"label":f"{m.user.get_full_name()} - {m.user.username}" if m.user.get_full_name() else m.user.username,
        "employee_id":m.employee_id,"photo_url":reverse("accounts:personnel_photo",args=[m.pk]) if m.has_photo else ""} for m in page],
        "page":page.number,"has_more":page.has_next()})



@login_required
@require_GET
def position_personnel(request, business_id, position_id):
    entity = _scope(request, business_id)
    position = get_object_or_404(JobPosition, pk=position_id, business_entity=entity)
    q = request.GET.get("q", "").strip()[:150]
    rows = PersonnelPositionAssignment.objects.filter(
        position=position, membership__business_entity=entity, ended_at__isnull=True,
    ).filter(Q(unit__isnull=True) | Q(unit__business_entity=entity)).select_related("membership__user", "unit")
    if q:
        rows = rows.filter(Q(membership__employee_id__icontains=q) |
                           Q(membership__user__username__icontains=q) |
                           Q(membership__user__first_name__icontains=q) |
                           Q(membership__user__last_name__icontains=q))
    status = request.GET.get("status", "")
    if status in ("active", "pending", "inactive"):
        rows = rows.filter(membership__lifecycle_status=status)
    rows = rows.annotate(has_photo=Exists(PersonnelPhoto.objects.filter(membership_id=OuterRef("membership_id"))))
    pagination = listing_pagination(request, rows.order_by("membership__user__last_name", "membership__user__first_name", "pk"))
    return render(request, "organization/position_personnel.html", {
        "entity": entity, "position": position, "q": q, "status": status, **pagination,
    })


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def bulk_position(request, business_id, position_id):
    from django.core import signing
    from apps.accounts.models import BusinessEntityStaffMembership
    entity = _scope(request, business_id)
    position = get_object_or_404(JobPosition, pk=position_id, business_entity=entity, is_active=True)
    members = BusinessEntityStaffMembership.objects.filter(
        business_entity=entity, lifecycle_status__in=["pending", "active"]
    ).select_related("user").order_by("user__last_name", "user__first_name", "pk")
    units = OrganizationUnit.objects.filter(business_entity=entity, is_active=True).order_by("name", "pk")
    def member_option(member):
        label = f"{member.user.get_full_name() or member.user.username} — {member.employee_id} (@{member.user.username})"
        return {"id": str(member.pk), "label": label}

    if request.method == "GET" and "options" in request.GET:
        current = PersonnelPositionAssignment.objects.filter(
            membership_id=OuterRef("pk"), ended_at__isnull=True, position__business_entity=entity,
        ).filter(Q(unit__isnull=True) | Q(unit__business_entity=entity))
        matches = members.annotate(
            has_photo=Exists(PersonnelPhoto.objects.filter(membership_id=OuterRef("pk"))),
            current_title=current.values("position__title")[:1],
            current_unit=current.values("unit__name")[:1],
        )
        status = request.GET.get("status")
        if status in ("active", "pending"):
            matches = matches.filter(lifecycle_status=status)
        assignment = request.GET.get("assignment")
        if assignment == "free":
            matches = matches.filter(~Exists(current))
        elif assignment == "same":
            matches = matches.filter(Exists(current.filter(position=position)))
        elif assignment == "other":
            matches = matches.filter(Exists(current.exclude(position=position)))
        for term in request.GET.get("q", "")[:150].split()[:8]:
            matches = matches.filter(
                Q(user__first_name__icontains=term) | Q(user__last_name__icontains=term)
                | Q(user__username__icontains=term) | Q(employee_id__icontains=term)
            )
        pagination = listing_pagination(request, matches)
        page = pagination["page_obj"]
        return JsonResponse({
            "results": [dict(member_option(m), name=m.user.display_name, username=m.user.username,
                             employee=m.employee_id, status=m.lifecycle_status, position=m.current_title,
                             unit=m.current_unit, photo=reverse("accounts:personnel_photo", args=[m.pk])
                             if m.has_photo else None) for m in page],
            "page": page.number, "pages": page.paginator.num_pages, "range": pagination["page_range"],
            "count": page.paginator.count, "start": page.start_index(), "end": page.end_index(),
        })

    class BatchForm(forms.Form):
        unit = forms.ModelChoiceField(queryset=units, required=False, label="Organization unit",
                                      empty_label="No unit assigned",
                                      widget=forms.Select(attrs={"class": "form-select"}))
        personnel = forms.ModelMultipleChoiceField(queryset=members)
    salt = "organization.bulk-position.v1"
    form = BatchForm(request.POST if request.method == "POST" else None)
    context = {"entity": entity, "position": position, "form": form}
    if request.method == "POST":
        if "confirm" in request.POST:
            try:
                data = signing.loads(request.POST.get("token", ""), salt=salt, max_age=900)
                if (data["actor"], data["business"], data["position"]) != (request.user.pk, entity.pk, position.pk):
                    raise ValidationError("Invalid assignment review.")
                counts = services.bulk_assign_position(actor=request.user, business_entity=entity,
                    position_id=position.pk, unit_id=data["unit"],
                    expected_assignments={int(k): value for k, value in data["expected"].items()},
                    confirm_replacements=True)
                messages.success(request, f"Assigned: {counts['assigned']}; replaced: {counts['replaced']}; unchanged: {counts['unchanged']}.")
                return redirect("organization:position_personnel", entity.pk, position.pk)
            except (signing.BadSignature, ValidationError):
                form = BatchForm()
                context.update(form=form, review_error="Review expired or appointments changed. Select personnel and review again.")
        elif "review" in request.POST and form.is_valid():
            selected = list(form.cleaned_data["personnel"][:101])
            if not 1 <= len(selected) <= 100:
                form.add_error("personnel", "Select between 1 and 100 personnel.")
            else:
                unit = form.cleaned_data["unit"]
                unit_id = unit.pk if unit else None
                current = {}
                for appointment in PersonnelPositionAssignment.objects.filter(
                    membership__in=selected, ended_at__isnull=True
                ).select_related("position", "unit"):
                    if (appointment.membership_id in current or appointment.position.business_entity_id != entity.pk
                            or (appointment.unit_id and appointment.unit.business_entity_id != entity.pk)):
                        form.add_error(None, "Current appointments require reconciliation.")
                        break
                    current[appointment.membership_id] = appointment
                if not form.errors:
                    rows = []
                    expected = {}
                    for member in selected:
                        old = current.get(member.pk)
                        expected[member.pk] = old.pk if old else None
                        action = ("New appointment" if not old else "Replace position" if old.position_id != position.pk
                                  else "Transfer unit" if old.unit_id != unit_id else "Unchanged")
                        rows.append({"member": member, "old": old, "action": action})
                    context.update(rows=rows, unit=unit, token=signing.dumps({
                        "actor": request.user.pk, "business": entity.pk, "position": position.pk,
                        "unit": unit_id, "expected": expected}, salt=salt))
    if "token" not in context:
        selected_ids = form.cleaned_data.get("personnel") if form.is_bound and form.errors else None
        context["selected"] = [
            member_option(m)
            for m in (selected_ids[:100] if selected_ids is not None else [])
        ]
    return render(request, "organization/bulk_position.html", context)
