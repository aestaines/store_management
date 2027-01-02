"""Branch-scoped seller review and explicit storefront ordering opt-in."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.audit_logs import services as audit
from apps.core import store_commerce
from apps.customers import discovery_policy
from apps.customers.discovery_views import fields
from apps.customers.models import CustomerStorefront
from . import services
from .models import OrderRequest, StorefrontOrdering


def storefront_for(scope):
    return CustomerStorefront.objects.filter(business_id=scope.business_id, branch_id=scope.branch_id).first()


@login_required
@never_cache
@require_GET
def queue(request):
    with store_commerce.seller_access(request, store_commerce.VIEW) as (scope, business):
        rows = services.seller_orders(scope)
        status = request.GET.get("status", "")
        query = request.GET.get("q", "").strip()[:100]
        if status in OrderRequest.Status.values:
            rows = rows.filter(status=status)
        if query:
            rows = rows.filter(Q(customer_name__icontains=query) | Q(reference__istartswith=query.removeprefix("REQ-")))
        page = Paginator(rows, 25).get_page(request.GET.get("page"))
        storefront = storefront_for(scope)
        ordering = StorefrontOrdering.objects.filter(storefront=storefront, branch_id=scope.branch_id).first() if storefront else None
        from apps.customers.branding import allowed as branding_allowed
        return render(request, "commerce/queue.html", {
            "can_brand": branding_allowed(request.user, scope),
            "page": page, "query": query, "status": status, "statuses": OrderRequest.Status.choices,
            "storefront": storefront, "ordering": ordering, "workspace_revision": scope.revision,
            "can_configure": store_commerce.visible(request.user, scope, store_commerce.CONFIGURE),
        })


@login_required
@never_cache
@require_POST
def configure(request):
    fields(request, ("workspace_revision", "enabled", "pickup", "delivery", "return_to"))
    destination = request.POST.get("return_to", "queue")
    if destination not in {"queue", "storefront"}:
        raise PermissionDenied
    with store_commerce.seller_access(request, store_commerce.CONFIGURE) as (scope, business):
        if business.primary_owner_id != request.user.pk:
            raise PermissionDenied
        storefront = storefront_for(scope)
        if not storefront:
            raise PermissionDenied("Assign the storefront to this branch first.")
        keys = ("enabled", "pickup", "delivery")
        if any(request.POST.get(key, "") not in ("", "on") for key in keys):
            raise PermissionDenied
        values = {key: request.POST.get(key) == "on" for key in keys}
        if values["enabled"] and not (values["pickup"] or values["delivery"]):
            messages.error(request, "Enable pickup or delivery.")
        elif values["enabled"] and not discovery_policy.eligible(storefront):
            messages.error(request, "Publish an eligible storefront before enabling ordering.")
        else:
            row, _ = StorefrontOrdering.objects.update_or_create(
                storefront=storefront, defaults={"branch_id": scope.branch_id, **values})
            audit.record(audit.Action.UPDATE, "commerce", request=request, user=request.user, instance=row,
                         new=values, message="Storefront ordering settings updated")
            messages.success(request, "Ordering settings saved.")
    return redirect("customer_portal:storefront" if destination == "storefront" else "commerce:queue")


@login_required
@never_cache
@require_GET
def detail(request, reference):
    with store_commerce.seller_access(request, store_commerce.VIEW) as (scope, business):
        order = get_object_or_404(services.seller_orders(scope).prefetch_related("lines"), reference=reference)
        return render(request, "commerce/detail.html", {
            "order": order, "workspace_revision": scope.revision,
            "can_review": store_commerce.visible(request.user, scope, store_commerce.REVIEW),
            "review_actions": services.review_actions(order),
            "timeline": order.notices.order_by("created_at", "pk"),
        })


@login_required
@never_cache
@require_POST
def review(request, reference):
    fields(request, ("workspace_revision", "operation", "expected", "note"))
    with store_commerce.seller_access(request, store_commerce.REVIEW) as (scope, business):
        try:
            note = request.POST.get("note", "")
            if len(note) > 500:
                raise ValidationError("Keep the review note within 500 characters.")
            services.review(request.user, scope, reference, operation=request.POST.get("operation"),
                            expected=request.POST.get("expected"), note=note, request=request)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Request updated.")
    return redirect("commerce:detail", reference=reference)
