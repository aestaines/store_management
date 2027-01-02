"""Preparation staff and drivers use independent, branch-scoped pages."""
from django.contrib import messages
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.http import JsonResponse, Http404
from uuid import uuid4
from apps.customers import portal_uploads
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from apps.core import store_commerce, store_fulfillment
from apps.customers.discovery_views import fields
from . import documents, driver_cash, driver_history, fulfillment, payments, services, tracking

@login_required
@never_cache
@require_GET
def queue(request):
    with store_fulfillment.access(request, "preparation", "view") as (scope, business):
        rows = services.seller_orders(scope).filter(status="confirmed", preparation__in=["queued", "preparing", "prepared"])
        if "slip" in request.GET or "acknowledgment" in request.GET:
            return documents.from_queue(request, rows, allow_ack=False)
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
        page = Paginator(rows.filter(filters[tab]).select_related("preparing_by", "prepared_by", "payment_arrangement", "driver_cash")
                         .prefetch_related("lines").order_by("created_at", "pk"), int(per_page)).get_page(request.GET.get("page"))
        for order in page:
            documents.set_availability(order)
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

DELIVERY_TABS = (
    ("preparing", "Preparing", "fa-hourglass-half",
     Q(status="confirmed", preparation__in=["queued", "preparing"], handed_over_at__isnull=True)),
    ("prepared", "Prepared", "fa-box-open",
     Q(status="confirmed", preparation__in=["prepared", ""], handed_over_at__isnull=True)),
    ("dispatched", "Out for delivery", "fa-truck",
     Q(status="dispatched", handed_over_at__isnull=True)),
    ("delivered", "Delivered", "fa-circle-check",
     Q(status="completed") | Q(handed_over_at__isnull=False)),
)
COD_PENDING = Q(status="dispatched", handed_over_at__isnull=False, driver__isnull=False,
                sale__isnull=True, payment_arrangement__method="cod", payment_arrangement__status="due")


def delivery_rows(scope):
    return services.seller_orders(scope).filter(method="delivery", status__in=["confirmed", "dispatched", "completed"])


def delivery_stage(order):
    if order.status == "completed" or order.handed_over_at:
        return "delivered"
    if order.status == "dispatched":
        return "dispatched"
    return "prepared" if order.preparation in ("prepared", "") else "preparing"


def delivery_destination(order):
    return redirect(reverse("commerce:delivery") + "?tab=" + delivery_stage(order))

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
        if "slip" in request.GET or "acknowledgment" in request.GET:
            return documents.from_queue(request, rows)
        if "proof" in request.GET or "tracking" in request.GET:
            kind = "proof" if "proof" in request.GET else "tracking"
            if set(request.GET) != {kind} or len(request.GET.getlist(kind)) != 1:
                raise Http404
            try:
                from uuid import UUID
                reference = UUID(request.GET[kind])
            except (ValueError, TypeError):
                raise Http404
            order = get_object_or_404(rows, reference=reference)
            if kind == "proof":
                return portal_uploads.serve(order.delivery_proof_key, "order_delivery", attachment=True)
            return JsonResponse(tracking.public_state(order))
        query = request.GET.get("q", "").strip()[:100]
        rows = services.search_seller_orders(rows, query)
        filters = {key: condition for key, _, _, condition in DELIVERY_TABS}
        counts = rows.aggregate(**{key: Count("pk", filter=condition) for key, condition in filters.items()},
                                cod_pending=Count("pk", filter=COD_PENDING))
        day = driver_history.selected_day(request.GET.get("day"))
        own = driver_history.own_orders(scope, request.user.pk, query)
        tabs = [{"key": key, "label": label, "icon": icon, "count": counts[key]}
                for key, label, icon, _ in DELIVERY_TABS]
        tabs.append({"key": "mine", "label": "My deliveries", "icon": "fa-clipboard-list",
                     "count": own.filter(driver_history.activity_on(day)).count()})
        tab = request.GET.get("tab")
        if tab not in {*filters, "mine"}:
            priority = ("prepared", "dispatched", "preparing", "delivered") if manage else (
                "dispatched", "prepared", "preparing", "delivered")
            tab = next((key for key in priority if counts[key]), priority[0])
        per_page = request.GET.get("per_page", "25")
        if per_page not in ("25", "50", "100"):
            per_page = "25"
        if tab == "mine":
            cash_only = request.GET.get("cash_due") == "1"
            context = driver_history.listing(own, request.user.pk, day, cash_only, int(per_page), request.GET.get("page"))
            for order in context["page"]:
                documents.set_availability(order)
                order.action_tab = delivery_stage(order) if order.status in ("confirmed", "dispatched", "completed") else ""
            return render(request, "commerce/delivery.html", {
                **context, "tab": tab, "tabs": tabs, "query": query, "per_page": per_page,
                "page_sizes": ("25", "50", "100"), "mine_day": day.isoformat(), "cash_only": cash_only,
                "cod_pending_count": counts["cod_pending"], "can_manage": manage, "can_deliver": deliver,
                "actor_id": request.user.pk,
            })
        cod_only = tab == "delivered" and request.GET.get("cod_pending") == "1"
        tab_rows = rows.filter(filters[tab])
        if cod_only:
            tab_rows = tab_rows.filter(COD_PENDING)
        if tab == "delivered":
            # Outstanding COD stays at the top until the business verifies cash.
            tab_rows = tab_rows.annotate(cash_priority=Case(
                When(COD_PENDING, then=Value(0)), default=Value(1), output_field=IntegerField()
            )).order_by("cash_priority", "-handed_over_at", "-updated_at", "-pk")
        else:
            tab_rows = tab_rows.order_by("created_at", "pk")
        page = Paginator(tab_rows, int(per_page)).get_page(request.GET.get("page"))
        for order in page:
            documents.set_availability(order)
            order.default_collection_reference = documents.collection_reference(order)
            collection = getattr(order, "driver_cash", None)
            order.can_receive_driver_cash = bool(manage and collection and
                driver_cash.eligible(order, getattr(order, "payment_arrangement", None)) and
                (request.user.pk != order.driver_id or request.user.pk == business.primary_owner_id))
            order.remittance_key = uuid4() if order.can_receive_driver_cash else None
            order.tracking_state = tracking.public_state(order)
        return render(request, "commerce/delivery.html", {"page": page,
            "tab": tab, "tabs": tabs, "query": query, "per_page": per_page, "mine_day": day.isoformat(),
            "page_sizes": ("25", "50", "100"), "cod_pending_count": counts["cod_pending"], "cod_only": cod_only,
            "workspace_revision": scope.revision, "can_manage": manage, "can_deliver": deliver,
            "can_review_order": store_commerce.visible(request.user, scope, store_commerce.REVIEW),
            "drivers": fulfillment.drivers(scope, business) if manage else [], "actor_id": request.user.pk,
            "delivery_map_tiles": settings.DELIVERY_MAP_TILE_URL,
            "delivery_map_attribution": settings.DELIVERY_MAP_ATTRIBUTION,
            "cash_summary": driver_cash.delivery_summary(scope, driver_id=None if manage else request.user.pk)
                            if tab == "delivered" else []})

@login_required
@never_cache
@require_POST
def manage(request, reference):
    operation = request.POST.get("operation")
    fields(request, ("workspace_revision", "expected", "operation", "expected_payment", "received_amount",
                     "collection_reference", "actual_receipt", "remittance_key") if operation == "remit_cash"
           else ("workspace_revision", "expected", "operation", "driver"))
    with store_fulfillment.access(request, "delivery", "manage") as (scope, business):
        order = get_object_or_404(delivery_rows(scope).select_for_update(), reference=reference)
        try:
            if order.status != request.POST.get("expected"):
                raise ValidationError("Order status changed. Reopen the delivery queue.")
            if operation == "remit_cash":
                arrangement = payments.arrangement_for(order, lock=True)
                if not arrangement or arrangement.status != request.POST.get("expected_payment"):
                    raise ValidationError("Payment status changed. Reopen the delivery.")
                driver_cash.remit(order, arrangement, request.user, request.POST, request, authorized_dispatcher=True)
                from django.utils import timezone
                arrangement.reviewed_at, arrangement.reviewed_by = timezone.now(), request.user
                arrangement.save()
                messages.success(request, "Actual driver remittance recorded.")
                return delivery_destination(order)
            eligible = {str(u.pk): u for u in fulfillment.drivers(scope, business)}
            if request.POST.get("operation") == "assign":
                driver = eligible.get(request.POST.get("driver"))
                if not driver:
                    raise ValidationError("Select an active authorized branch driver.")
                fulfillment.assign(order, request.user, driver, request)
            elif request.POST.get("operation") == "dispatch":
                raise ValidationError("The assigned driver must accept and start the delivery.")
            else:
                raise PermissionDenied
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Delivery updated. Payment status unchanged.")
        order.refresh_from_db(fields=["status", "preparation", "handed_over_at"])
    return delivery_destination(order)

@login_required
@never_cache
@require_POST
def deliver(request, reference):
    operation = request.POST.get("operation", "handover")
    if operation in {"track_start", "track_update", "track_stop"}:
        fields(request, ("workspace_revision", "operation", "latitude", "longitude", "accuracy", "tracking_key"))
        with store_fulfillment.access(request, "delivery", "deliver") as (scope, business):
            order = get_object_or_404(delivery_rows(scope).select_for_update(), reference=reference)
            if order.driver_id != request.user.pk:
                raise PermissionDenied
            try:
                state = tracking.update(order, operation, request.POST)
            except ValidationError as exc:
                return JsonResponse({"error": " ".join(exc.messages)}, status=400)
            return JsonResponse(state)
    if operation == "start_delivery":
        fields(request, ("workspace_revision", "operation", "expected"))
        with store_fulfillment.access(request, "delivery", "deliver") as (scope, business):
            order = get_object_or_404(delivery_rows(scope).select_for_update(), reference=reference)
            if order.driver_id != request.user.pk:
                raise PermissionDenied
            try:
                # The same button may be submitted twice; do not reset the original start time.
                if order.status == "dispatched" and order.driver_started_at and not order.handed_over_at:
                    messages.info(request, "You have already started this delivery.")
                else:
                    order = services.review(request.user, scope, reference, operation="dispatch",
                                            expected=request.POST.get("expected"), note="",
                                            request=request, delivery_dispatch=True)
                    messages.success(request, "Delivery started. Share your GPS location before leaving safely.")
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
            return delivery_destination(order)
    if operation not in {"handover", "report_cash"}:
        raise PermissionDenied
    if operation == "handover":
        if (request.GET or set(request.POST) - {"csrfmiddlewaretoken", "workspace_revision", "operation", "note"}
                or any(len(v) != 1 for _, v in request.POST.lists()) or set(request.FILES) - {"proof"}
                or any(len(v) != 1 for _, v in request.FILES.lists())):
            raise PermissionDenied
    else:
        fields(request, ("workspace_revision", "operation", "received_amount", "collection_reference", "actual_receipt"))
    with store_fulfillment.access(request, "delivery", "deliver", allow_files=operation == "handover") as (scope, business):
        order = get_object_or_404(delivery_rows(scope).select_for_update(), reference=reference)
        if order.driver_id != request.user.pk and not store_fulfillment.visible(request.user, scope, "delivery", "manage"):
            raise PermissionDenied
        try:
            if operation == "report_cash":
                driver_cash.report(order, payments.arrangement_for(order, lock=True),
                                   request.user, request.POST, request)
            else:
                fulfillment.handover(order, request.user, request.POST.get("note", ""), request,
                                     upload=request.FILES.get("proof"))
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            if operation == "report_cash":
                messages.success(request, "COD collection reported. Remit actual cash to the authorized store receiver.")
            else:
                messages.success(request, "Delivered. Cash collection must be recorded separately.")
    return delivery_destination(order)
