"""Preparation staff and drivers use independent, branch-scoped pages."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from apps.core import store_fulfillment
from apps.customers.discovery_views import fields
from . import fulfillment, services

@login_required
@never_cache
@require_GET
def queue(request):
    with store_fulfillment.access(request, "preparation", "view") as (scope, business):
        rows = services.seller_orders(scope).filter(status="confirmed", preparation__in=["queued", "preparing", "prepared"])
        waiting = Q(preparation="queued") | Q(preparation="preparing", preparing_by__isnull=True)
        mine = Q(preparation="preparing", preparing_by=request.user)
        in_progress = Q(preparation="preparing", preparing_by__isnull=False)
        filters = {"active": waiting | in_progress, "waiting": waiting, "mine": mine,
                   "preparing": in_progress, "prepared": Q(preparation="prepared")}
        tab = request.GET.get("tab", "active")
        if tab not in filters:
            tab = "active"
        query = request.GET.get("q", "").strip()[:100]
        rows = services.search_seller_orders(rows, query)
        counts = rows.aggregate(**{key: Count("pk", filter=condition) for key, condition in filters.items()})
        tabs = [{"key": key, "label": label, "count": counts[key]} for key, label in
                (("active", "All active"), ("waiting", "Waiting"), ("mine", "My work"),
                 ("preparing", "In preparation"), ("prepared", "Prepared"))]
        per_page = request.GET.get("per_page", "25")
        if per_page not in ("25", "50", "100"):
            per_page = "25"
        page = Paginator(rows.filter(filters[tab]).select_related("preparing_by", "prepared_by")
                         .prefetch_related("lines").order_by("created_at", "pk"), int(per_page)).get_page(request.GET.get("page"))
        return render(request, "commerce/preparation.html", {
            "page": page, "tabs": tabs, "tab": tab, "query": query, "per_page": per_page,
            "page_sizes": ("25", "50", "100"), "actor_id": request.user.pk,
            "can_override": business.primary_owner_id == request.user.pk,
            "workspace_revision": scope.revision,
            "can_prepare": store_fulfillment.visible(request.user, scope, "preparation", "prepare")})

@login_required
@never_cache
@require_POST
def prepare(request, reference):
    fields(request, ("workspace_revision", "expected", "operation", "note"))
    with store_fulfillment.access(request, "preparation", "prepare") as (scope, business):
        order = get_object_or_404(services.seller_orders(scope).select_for_update(), reference=reference)
        try:
            fulfillment.change_preparation(order, request.user, request.POST.get("expected"),
                                           request.POST.get("operation"), request,
                                           can_override=business.primary_owner_id == request.user.pk,
                                           note=request.POST.get("note", ""))
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Preparation updated. Payment status unchanged.")
    return redirect("commerce:preparation")

def delivery_rows(scope):
    return services.seller_orders(scope).filter(method="delivery", status__in=["confirmed", "dispatched", "completed"])

@login_required
@never_cache
@require_GET
def delivery(request):
    with store_fulfillment.access(request, "delivery", "view") as (scope, business):
        manage = store_fulfillment.visible(request.user, scope, "delivery", "manage")
        deliver = store_fulfillment.visible(request.user, scope, "delivery", "deliver")
        rows = delivery_rows(scope).select_related("driver", "payment_arrangement")
        if not manage:
            rows = rows.filter(driver=request.user)
        return render(request, "commerce/delivery.html", {"page": Paginator(rows, 25).get_page(request.GET.get("page")),
            "workspace_revision": scope.revision, "can_manage": manage, "can_deliver": deliver,
            "drivers": fulfillment.drivers(scope, business) if manage else [], "actor_id": request.user.pk})

@login_required
@never_cache
@require_POST
def manage(request, reference):
    fields(request, ("workspace_revision", "expected", "operation", "driver"))
    with store_fulfillment.access(request, "delivery", "manage") as (scope, business):
        order = get_object_or_404(delivery_rows(scope).select_for_update(), reference=reference)
        try:
            if order.status != request.POST.get("expected"):
                raise ValidationError("Order status changed. Reopen the delivery queue.")
            eligible = {str(u.pk): u for u in fulfillment.drivers(scope, business)}
            if request.POST.get("operation") == "assign":
                driver = eligible.get(request.POST.get("driver"))
                if not driver:
                    raise ValidationError("Select an active authorized branch driver.")
                fulfillment.assign(order, request.user, driver, request)
            elif request.POST.get("operation") == "dispatch":
                if str(order.driver_id) not in eligible:
                    raise ValidationError("Assign an active authorized driver first.")
                services.review(request.user, scope, reference, operation="dispatch", expected="confirmed",
                                note="", request=request, delivery_dispatch=True)
            else:
                raise PermissionDenied
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Delivery updated. Payment status unchanged.")
    return redirect("commerce:delivery")

@login_required
@never_cache
@require_POST
def deliver(request, reference):
    fields(request, ("workspace_revision", "note"))
    with store_fulfillment.access(request, "delivery", "deliver") as (scope, business):
        order = get_object_or_404(delivery_rows(scope).select_for_update(), reference=reference)
        if order.driver_id != request.user.pk and not store_fulfillment.visible(request.user, scope, "delivery", "manage"):
            raise PermissionDenied
        try:
            fulfillment.handover(order, request.user, request.POST.get("note", ""), request)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Delivered. Cash collection must be recorded separately.")
    return redirect("commerce:delivery")
