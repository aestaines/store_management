"""Customer-only cart and request history."""
import re
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.template.loader import render_to_string
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.core.authorization_scope import valid_scope_id
from apps.customers import portal_policy, portal_uploads
from apps.core.action_registry import COMMERCE
from apps.core.runtime_module_security import coordinated_runtime_transaction
from apps.customers.discovery_views import fields
from . import forms, policy, services, payments, capacity, progress, documents
from .models import OrderRequest


def context(request):
    return {"portal_only": portal_policy.portal_only(request.user), "discovery": True,
            "commerce_portal_available": True}


@login_required
@never_cache
@require_GET
def cart(request, pk):
    policy.buyer(request.user)
    storefront = policy.buyer_storefront(pk)
    settings_row, connection = policy.require_ordering(request.user, storefront)
    basket, lines = services.view_cart(request.user, storefront)
    selection = services.summarize_cart(lines, storefront.branch)
    retry = request.session.pop("commerce_checkout_retry", None)
    if not isinstance(retry, dict) or retry.get("buyer") != request.user.pk or retry.get("storefront") != storefront.pk:
        retry = {}
    initial = retry.get("fields", {})
    initial_kind = initial.get("kind", OrderRequest.Kind.ORDER)
    if initial_kind not in OrderRequest.Kind.values:
        initial_kind = OrderRequest.Kind.ORDER
    form = forms.SubmitForm(settings_row=settings_row, connection=connection, initial={
        **initial, "revision": basket.revision, "kind": initial_kind, "agree_price": False,
        "price_token": services.order_price_token(request.user, storefront, basket, lines),
    }) if lines else None
    return render(request, "customer_portal/cart.html", {
        **context(request), "storefront": storefront, "basket": basket, "lines": lines, "form": form,
        "selection": selection, "initial_kind": initial_kind,
        "checkout_error": retry.get("error", ""),
        "initial_payment": initial.get("payment_method", ""),
        "payment_choices": form.payment_choices if form else [],
    })


@login_required
@never_cache
@require_POST
def cart_change(request, pk):
    policy.buyer(request.user)
    group_fields = {key for key in request.POST if re.fullmatch(r"menu_group_[0-9]{1,2}", key)}
    fields(request, ("listing", "line", "operation", "quantity", "revision", "selected", "menu_revision", "menu_choice", *group_fields),
           repeated={"menu_choice", *group_fields})
    menu_choices = request.POST.getlist("menu_choice")
    if group_fields:
        if "menu_choice" in request.POST or len(group_fields) > 60:
            raise Http404
        for field in group_fields:
            group = field.removeprefix("menu_group_")
            values = request.POST.getlist(field)
            if any(not value.startswith(group + ":") for value in values):
                raise Http404
            menu_choices.extend(values)
    operation = request.POST.get("operation")
    def identifier(key):
        raw = request.POST.get(key, "")
        if not raw.isascii() or not raw.isdecimal() or len(raw) > 19 or not valid_scope_id(int(raw)):
            raise Http404
        return int(raw)
    listing_id = line_id = None
    if operation in {"select_all", "select_orderable"}:
        if "listing" in request.POST or "line" in request.POST:
            raise Http404
    elif operation == "add":
        if "line" in request.POST:
            raise Http404
        listing_id = identifier("listing")
    elif "line" in request.POST:
        if "listing" in request.POST:
            raise Http404
        line_id = identifier("line")
    else:
        listing_id = identifier("listing")
    is_json = request.headers.get("Accept") == "application/json"
    try:
        count = services.change_cart(request.user, pk, listing_id=listing_id,
                                     operation=operation,
                                     raw_quantity=request.POST.get("quantity"),
                                     revision=request.POST.get("revision"), selected=request.POST.get("selected"),
                                     line_id=line_id, menu_revision=request.POST.get("menu_revision"),
                                     menu_choices=menu_choices)
    except ValidationError as exc:
        error = " ".join(exc.messages)
        if is_json:
            return JsonResponse({"error": error}, status=400)
        messages.error(request, error)
    else:
        if is_json:
            result = {"count": count, "message": "Cart updated."}
            if request.headers.get("X-Cart-View") == "1":
                storefront = policy.buyer_storefront(pk)
                policy.require_ordering(request.user, storefront)
                basket, lines = services.view_cart(request.user, storefront)
                data = {"storefront": storefront, "basket": basket, "lines": lines,
                        "selection": services.summarize_cart(lines, storefront.branch), "initial_kind": OrderRequest.Kind.ORDER}
                result.update(
                    count=len(lines), empty=not lines, revision=str(basket.revision) if basket else "",
                    price_token=services.order_price_token(request.user, storefront, basket, lines),
                    items_html=render_to_string("customer_portal/_cart_items.html", data, request=request),
                    summary_html=render_to_string("customer_portal/_cart_summary.html", data, request=request),
                    status_html=render_to_string("customer_portal/_cart_checkout_status.html", data, request=request),
                )
            return JsonResponse(result)
        messages.success(request, "Cart updated.")
    return redirect("customer_portal:cart", pk=pk)


@login_required
@never_cache
@require_POST
def order_submit(request, pk):
    policy.buyer(request.user)
    fields(request, ("revision", "kind", "method", "requested_date", "contact", "address", "note", "price_token", "agree_price", "payment_method", "delivery_latitude", "delivery_longitude"))
    try:
        order, created = services.submit(request.user, pk, request.POST, request=request)
    except ValidationError as exc:
        error = " ".join(exc.messages)
        messages.error(request, error)
        # One-time, narrowly scoped retry details. Never carry forward a price
        # acceptance or stale revision/token. Avoid losing fulfillment details.
        lengths = {"kind": 8, "method": 8, "payment_method": 24, "requested_date": 10,
                   "contact": 100, "address": 300, "note": 500, "delivery_latitude": 20, "delivery_longitude": 20}
        request.session["commerce_checkout_retry"] = {
            "buyer": request.user.pk, "storefront": pk, "error": error[:2000],
            "fields": {key: request.POST.get(key, "")[:limit] for key, limit in lengths.items()},
        }
        return redirect("customer_portal:cart", pk=pk)
    request.session.pop("commerce_checkout_retry", None)
    messages.success(request, "Request sent to the seller." if created else "Request already submitted.")
    return redirect("customer_portal:order_detail", reference=order.reference)


@login_required
@never_cache
@require_GET
def order_history(request):
    policy.buyer(request.user)
    rows = services.buyer_orders(request.user).select_related("payment_arrangement")
    return render(request, "customer_portal/order_history.html", {
        **context(request), "page": Paginator(rows, 25).get_page(request.GET.get("page")),
    })


@login_required
@never_cache
@require_GET
def order_detail(request, reference):
    policy.buyer(request.user)
    order = get_object_or_404(services.buyer_orders(request.user).prefetch_related("lines"), reference=reference)
    if "document" in request.GET:
        return documents.from_detail(request, order)
    documents.set_availability(order)
    timeline = list(order.notices.order_by("created_at", "pk"))
    return render(request, "customer_portal/order_detail.html", {**context(request), "order": order, "timeline": timeline,
        "progress": progress.order_progress(order, timeline), **payments.view_context(order), **capacity.note_context(order)})


@login_required
@never_cache
@require_POST
def order_payment_proof(request, reference):
    policy.buyer(request.user)
    if (request.GET or set(request.POST) - {"csrfmiddlewaretoken", "transfer_reference"}
            or any(len(values) != 1 for _, values in request.POST.lists())
            or set(request.FILES) != {"proof"} or len(request.FILES.getlist("proof")) != 1):
        raise PermissionDenied
    original = get_object_or_404(services.buyer_orders(request.user), reference=reference)
    key = None
    try:
        with coordinated_runtime_transaction(original.business_id, (COMMERCE,)):
            policy.buyer(request.user)
            order = get_object_or_404(services.buyer_orders(request.user).select_for_update(), reference=reference)
            row = payments.arrangement_for(order, lock=True)
            if not row:
                raise ValidationError("No payment arrangement exists for this order.")
            key = payments.submit_proof(order, row, reference=request.POST.get("transfer_reference"), upload=request.FILES["proof"], request=request)
    except ValidationError as exc:
        if key:
            portal_uploads.storage().delete(key)
        messages.error(request, " ".join(exc.messages))
    except Exception:
        if key:
            portal_uploads.storage().delete(key)
        raise
    else:
        messages.success(request, "Payment proof submitted. Wait for seller verification.")
    return redirect("customer_portal:order_detail", reference=reference)


@login_required
@never_cache
@require_POST
def order_cancel(request, reference):
    policy.buyer(request.user)
    fields(request, ("expected",))
    try:
        services.cancel(request.user, reference, request.POST.get("expected"), request=request)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        messages.success(request, "Request cancelled.")
    return redirect("customer_portal:order_detail", reference=reference)


@login_required
@never_cache
@require_GET
def notifications(request):
    policy.buyer(request.user)
    rows = services.buyer_notices(request.user).select_related("order")
    return render(request, "customer_portal/notifications.html", {
        **context(request), "page": Paginator(rows, 25).get_page(request.GET.get("page")),
    })


@login_required
@never_cache
@require_POST
def open_notification(request, pk):
    policy.buyer(request.user)
    fields(request, ())
    notice = get_object_or_404(services.buyer_notices(request.user).select_related("order"), pk=pk)
    services.buyer_notices(request.user).filter(pk=notice.pk, read_at__isnull=True).update(read_at=timezone.now())
    return redirect("customer_portal:order_detail", reference=notice.order.reference)


@login_required
@never_cache
@require_POST
def read_notifications(request):
    policy.buyer(request.user)
    fields(request, ())
    services.buyer_notices(request.user).filter(read_at__isnull=True).update(read_at=timezone.now())
    return redirect("customer_portal:notifications")
