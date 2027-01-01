"""Bound the rendered options without narrowing server-side form validation."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .models import BusinessEntity, Store
from .setup_scope import owned_businesses

LIMIT = 25


def label(entity):
    return f"{entity.registered_name} ({entity.code})"


def initial_options(form):
    field = form.fields["business_entity"]
    field.label_from_instance = label
    selected = str(form["business_entity"].value() or "")
    qs = field.queryset.order_by("registered_name", "pk")
    rows = list(qs[:LIMIT])
    if selected.isascii() and selected.isdecimal() and len(selected) <= 19:
        if all(str(row.pk) != selected for row in rows):
            rows.extend(qs.filter(pk=selected))
    field.widget.choices = [("", field.empty_label or "Select business")] + [(row.pk, label(row)) for row in rows]


@never_cache
@login_required
@require_GET
def options(request):
    mode = request.GET.get("mode")
    if mode == "owner":
        if not request.user.is_superuser:
            raise PermissionDenied
        entities = BusinessEntity.objects.filter(is_active=True, primary_owner__isnull=True)
        business = request.GET.get("branches")
        if business:
            if not (business.isascii() and business.isdecimal() and len(business) <= 19):
                raise PermissionDenied
            stores = Store.objects.filter(business_entity__in=entities.filter(pk=business), is_active=True)
            return JsonResponse({"results": [[s.pk, f"{s.name} ({s.code})"] for s in stores.order_by("name", "pk")]})
    elif mode == "store":
        from .business_workspace_session import selected_business_id
        entities = BusinessEntity.objects.filter(is_active=True) if request.user.is_superuser else owned_businesses(request.user)
        selected = selected_business_id(request)
        if selected is not None:
            entities = entities.filter(pk=selected)
    else:
        raise PermissionDenied
    q = request.GET.get("q", "").strip()[:150]
    rows = list(entities.filter(Q(registered_name__icontains=q) | Q(code__icontains=q) |
                                Q(business_name__icontains=q)).order_by("registered_name", "pk")[:LIMIT + 1])
    return JsonResponse({"results": [[row.pk, label(row)] for row in rows[:LIMIT]], "more": len(rows) > LIMIT})
