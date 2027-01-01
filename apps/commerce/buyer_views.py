"""Customer-only cart and request history."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.core.authorization_scope import valid_scope_id
from apps.customers import portal_policy
from apps.customers.discovery_views import fields
from . import forms, policy, services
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
    settings_row, _ = policy.require_ordering(request.user, storefront)
    basket, lines = services.view_cart(request.user, storefront)
    form = forms.SubmitForm(settings_row=settings_row, initial={"revision": basket.revision}) if lines else None
    return render(request, "customer_portal/cart.html", {
        **context(request), "storefront": storefront, "basket": basket, "lines": lines, "form": form,
        "unavailable": any(not row["item"] for row in lines),
    })


@login_required
@never_cache
@require_POST
def cart_change(request, pk):
    policy.buyer(request.user)
    fields(request, ("listing", "operation", "quantity", "revision"))
    raw = request.POST.get("listing", "")
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 19 or not valid_scope_id(int(raw)):
        raise Http404
    is_json = request.headers.get("Accept") == "application/json"
    try:
        count = services.change_cart(request.user, pk, listing_id=int(raw),
                                     operation=request.POST.get("operation"),
                                     raw_quantity=request.POST.get("quantity"),
                                     revision=request.POST.get("revision"))
    except ValidationError as exc:
        error = " ".join(exc.messages)
        if is_json:
            return JsonResponse({"error": error}, status=400)
        messages.error(request, error)
    else:
        if is_json:
            return JsonResponse({"count": count, "message": "Cart updated."})
        messages.success(request, "Cart updated.")
    return redirect("customer_portal:cart", pk=pk)


@login_required
@never_cache
@require_POST
def order_submit(request, pk):
    policy.buyer(request.user)
    fields(request, ("revision", "kind", "method", "requested_date", "contact", "address", "note"))
    try:
        order, created = services.submit(request.user, pk, request.POST, request=request)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("customer_portal:cart", pk=pk)
    messages.success(request, "Request sent to the seller." if created else "Request already submitted.")
    return redirect("customer_portal:order_detail", reference=order.reference)


@login_required
@never_cache
@require_GET
def order_history(request):
    policy.buyer(request.user)
    rows = services.buyer_orders(request.user)
    return render(request, "customer_portal/order_history.html", {
        **context(request), "page": Paginator(rows, 25).get_page(request.GET.get("page")),
    })


@login_required
@never_cache
@require_GET
def order_detail(request, reference):
    policy.buyer(request.user)
    order = get_object_or_404(services.buyer_orders(request.user).prefetch_related("lines"), reference=reference)
    return render(request, "customer_portal/order_detail.html", {**context(request), "order": order})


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
