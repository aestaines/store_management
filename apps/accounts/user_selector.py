"""Search an explicitly authorized user queryset; never expand its scope."""
from django.db.models import Q, Subquery, OuterRef
from django.core.paginator import Paginator
from django.urls import reverse
from apps.accounts.models import PersonnelPhoto


def search_user_options(users, business, query="", page="1"):
    staff = business.staff_memberships.filter(user_id=OuterRef("pk"))
    users = users.annotate(selector_employee_id=Subquery(staff.values("employee_id")[:1]))
    for term in query[:200].split()[:8]:
        users = users.filter(Q(first_name__icontains=term) | Q(last_name__icontains=term)
                             | Q(username__icontains=term) | Q(email__icontains=term)
                             | Q(selector_employee_id__icontains=term))
    result = Paginator(users.order_by("first_name", "last_name", "username", "pk"), 20).get_page(page)
    photos = dict(PersonnelPhoto.objects.filter(membership__business_entity=business,
        membership__user_id__in=[user.pk for user in result]).values_list("membership__user_id", "membership_id"))
    return {"results": [{"id": user.pk, "label": (
        f"{user.get_full_name()} - {user.username}" if user.get_full_name() else user.username
    ), "employee_id": user.selector_employee_id or "",
        "photo_url": reverse("accounts:personnel_photo", args=[photos[user.pk]]) if user.pk in photos else ""} for user in result],
        "page": result.number, "has_more": result.has_next()}
