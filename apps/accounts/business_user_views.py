"""Read-only business identity directory; no global account mutations."""
from django.core.exceptions import PermissionDenied
from django.db.models import Q, F, Value, CharField, OuterRef, Subquery, Exists, BooleanField
from django.shortcuts import render
from django.views.decorators.http import require_GET
from apps.core.decorators import access_required
from apps.core.utils import listing_pagination
from .models import BusinessEntityStaffMembership, BusinessEntityMembership, PersonnelPhoto


@access_required()
@require_GET
def business_user_list(request):
    from .business_user_scope import business_user_scope
    entities, selected = business_user_scope(request)
    if not request.user.is_active or (not request.user.is_superuser and not entities.exists()):
        raise PermissionDenied
    business = str(selected.pk) if selected else request.GET.get("business", "")
    options = entities
    if business:
        if not business.isdecimal() or not entities.filter(pk=business).exists():
            raise PermissionDenied
        entities = entities.filter(pk=business)
    staff = BusinessEntityStaffMembership.objects.filter(business_entity__in=entities)
    admins = BusinessEntityMembership.objects.filter(business_entity__in=entities)
    matching_admin = admins.filter(business_entity_id=OuterRef("business_entity_id"), user_id=OuterRef("user_id"))
    matching_staff = staff.filter(business_entity_id=OuterRef("business_entity_id"), user_id=OuterRef("user_id"))
    staff = staff.annotate(admin_role=Subquery(matching_admin.values("role")[:1]),
        admin_active=Subquery(matching_admin.values("is_active")[:1]),
        staff_role=F("role"), staff_active=F("is_active"), staff_status=F("lifecycle_status"))
    admins = admins.annotate(has_staff=Exists(matching_staff)).filter(has_staff=False).annotate(
        admin_role=F("role"), admin_active=F("is_active"), staff_role=Value("", output_field=CharField()),
        staff_active=Value(False, output_field=BooleanField()), staff_status=Value("", output_field=CharField()),
        employee_id=Value("", output_field=CharField()))
    q = request.GET.get("q", "").strip()[:200]
    for term in q.split()[:8]:
        condition = Q(user__first_name__icontains=term) | Q(user__last_name__icontains=term) | Q(user__username__icontains=term) | Q(user__email__icontains=term) | Q(employee_id__icontains=term)
        condition |= (Q(business_entity__business_name__icontains=term)
                      | Q(business_entity__registered_name__icontains=term)
                      | Q(business_entity__code__icontains=term))
        staff = staff.filter(condition)
        admins = admins.filter(condition)
    fields = ("business_entity_id", "user_id", "user__first_name", "user__last_name", "user__username",
        "user__is_active", "business_entity__registered_name", "business_entity__business_name",
        "business_entity__code", "admin_role", "admin_active",
        "staff_role", "staff_active", "staff_status", "employee_id")
    qs = staff.order_by().values(*fields).union(admins.order_by().values(*fields), all=True).order_by(
        "user__first_name", "user__last_name", "user__username", "business_entity_id", "user_id")
    pagination = listing_pagination(request, qs)
    page_obj = pagination['page_obj']
    rows = list(page_obj.object_list)
    photos = {(business_id, user_id): membership_id for business_id, user_id, membership_id in PersonnelPhoto.objects.filter(
        membership__business_entity__in=entities, membership__user_id__in=[row["user_id"] for row in rows]
    ).values_list("membership__business_entity_id", "membership__user_id", "membership_id")}
    for row in rows:
        row["photo_membership_id"] = photos.get((row["business_entity_id"], row["user_id"]))
    page_obj.object_list = rows
    return render(request, "accounts/business_user_list.html", {
        **pagination, "q": q, "business": business,
        "entities": options, "selected_business": selected,
    })
