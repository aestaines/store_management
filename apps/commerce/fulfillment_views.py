"""Preparation staff and drivers use independent, branch-scoped pages."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from apps.core import store_commerce, store_fulfillment
from apps.customers.discovery_views import fields
from . import driver_cash, fulfillment, payments, services

@login_required
@never_cache
@require_GET
def queue(request):
    with store_fulfillment.access(request, "preparation", "view") as (scope, business):
        rows = services.seller_orders(scope).filter(status="confirmed", preparation__in=["queued", "preparing", "prepared"]).prefetch_related("lines").order_by("created_at", "pk")
        return render(request, "commerce/preparation.html", {"page": Paginator(rows, 25).get_page(request.GET.get("page")),
            "workspace_revision": scope.revision, "can_prepare": store_fulfillment.visible(request.user, scope, "preparation", "prepare")})

@login_required
@never_cache
@require_POST
def prepare(request, reference):
    fields(request, ("workspace_revision", "expected", "operation"))
    with store_fulfillment.access(request, "preparation", "prepare") as (scope, business):
        order = get_object_or_404(services.seller_orders(scope).select_for_update(), reference=reference)
        try:
            fulfillment.change_preparation(order, request.user, request.POST.get("expected"), request.POST.get("operation"), request)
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
        rows = delivery_rows(scope).select_related("driver", "payment_arrangement", "driver_cash")
        if not manage:
            rows = rows.filter(driver=request.user)
        return render(request, "commerce/delivery.html", {"page": Paginator(rows, 25).get_page(request.GET.get("page")),
            "workspace_revision": scope.revision, "can_manage": manage, "can_deliver": deliver,
            "can_review_order": store_commerce.visible(request.user, scope, store_commerce.REVIEW),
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
    operation = request.POST.get("operation", "handover")
    if operation not in {"handover", "report_cash"}:
        raise PermissionDenied
    fields(request, ("workspace_revision", "operation", "received_amount", "collection_reference", "actual_receipt")
           if operation == "report_cash" else ("workspace_revision", "operation", "note"))
    with store_fulfillment.access(request, "delivery", "deliver") as (scope, business):
        order = get_object_or_404(delivery_rows(scope).select_for_update(), reference=reference)
        if order.driver_id != request.user.pk and not store_fulfillment.visible(request.user, scope, "delivery", "manage"):
            raise PermissionDenied
        try:
            if operation == "report_cash":
                driver_cash.report(order, payments.arrangement_for(order, lock=True),
                                   request.user, request.POST, request)
            else:
                fulfillment.handover(order, request.user, request.POST.get("note", ""), request)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            if operation == "report_cash":
                messages.success(request, "COD collection reported. Remit actual cash to the business owner.")
            else:
                messages.success(request, "Delivered. Cash collection must be recorded separately.")
    return redirect("commerce:delivery")
