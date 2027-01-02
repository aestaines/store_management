"""Branch-scoped seller review and explicit storefront ordering opt-in."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.http import Http404
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.audit_logs import services as audit
from apps.core import store_commerce, store_fulfillment
from apps.customers import discovery_policy, portal_uploads
from apps.customers.discovery_views import fields
from apps.customers.models import CustomerStorefront
from . import services, payments, capacity, tracking, documents
from .models import OrderRequest, StorefrontOrdering, TransferProof, default_payment_channels


def storefront_for(scope):
    return CustomerStorefront.objects.filter(business_id=scope.business_id, branch_id=scope.branch_id).first()


@login_required
@never_cache
@require_GET
def queue(request):
    with store_commerce.seller_access(request, store_commerce.VIEW) as (scope, business):
        rows = services.seller_orders(scope).select_related("payment_arrangement", "driver_cash")
        status = request.GET.get("status", "")
        query = request.GET.get("q", "").strip()[:100]
        if status in OrderRequest.Status.values:
            rows = rows.filter(status=status)
        if query:
            rows = services.search_seller_orders(rows, query)
        page = Paginator(rows, 25).get_page(request.GET.get("page"))
        storefront = storefront_for(scope)
        ordering = StorefrontOrdering.objects.filter(storefront=storefront, branch_id=scope.branch_id).first() if storefront else None
        from apps.customers.branding import allowed as branding_allowed
        return render(request, "commerce/queue.html", {
            "can_brand": branding_allowed(request.user, scope),
            "can_prepare": store_fulfillment.visible(request.user, scope, "preparation"),
            "can_delivery": store_fulfillment.visible(request.user, scope, "delivery"),
            "page": page, "query": query, "status": status, "statuses": OrderRequest.Status.choices,
            "storefront": storefront, "ordering": ordering, "payment_rows": payments.config_rows(ordering), "workspace_revision": scope.revision,
            "can_configure": store_commerce.visible(request.user, scope, store_commerce.CONFIGURE),
        })


@login_required
@never_cache
@require_POST
def configure(request):
    section = request.POST.get("section", "")
    if section not in ("", "payments", "location"):
        raise PermissionDenied
    fields(request, ("workspace_revision", "return_to", "section", *payments.config_fields()) if section == "payments"
           else ("workspace_revision", "return_to", "section", "latitude", "longitude") if section == "location"
           else ("workspace_revision", "enabled", "pickup", "delivery", "return_to", "section"))
    destination = request.POST.get("return_to", "queue")
    if destination not in {"queue", "storefront"}:
        raise PermissionDenied
    with store_commerce.seller_access(request, store_commerce.CONFIGURE) as (scope, business):
        if business.primary_owner_id != request.user.pk:
            raise PermissionDenied
        storefront = storefront_for(scope)
        if not storefront:
            raise PermissionDenied("Assign the storefront to this branch first.")
        if section == "location":
            row = StorefrontOrdering.objects.filter(storefront=storefront, branch_id=scope.branch_id).first()
            try:
                if not row:
                    raise ValidationError("Save storefront ordering settings first.")
                row.delivery_origin = tracking.coordinates(request.POST.get("latitude"), request.POST.get("longitude"))
                row.save(update_fields=["delivery_origin", "updated_at"])
                audit.record(audit.Action.UPDATE, "commerce", request=request, instance=row,
                             new={"pickup_pin_configured": bool(row.delivery_origin)}, message="Storefront delivery origin updated")
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
            else:
                messages.success(request, "Store dispatch location saved.")
            return redirect("customer_portal:storefront" if destination == "storefront" else "commerce:queue")
        if section == "payments":
            row = StorefrontOrdering.objects.filter(storefront=storefront, branch_id=scope.branch_id).first()
            try:
                if not row:
                    raise ValidationError("Save storefront ordering settings first.")
                configured = payments.parse_config(request.POST)
                if not configured:
                    raise ValidationError("Select at least one payment method.")
                for method in ("pickup", "delivery"):
                    if row.enabled and getattr(row, method) and not any(payments.match_fulfillment(key, method) for key in configured):
                        raise ValidationError(f"Select at least one payment method for {method}.")
                row.payment_channels = configured
                row.save(update_fields=["payment_channels", "updated_at"])
                audit.record(audit.Action.UPDATE, "commerce", request=request, instance=row,
                             new={"payment_methods": sorted(configured)}, message="Storefront payment channels updated")
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
            else:
                messages.success(request, "Payment channels saved.")
            return redirect("customer_portal:storefront" if destination == "storefront" else "commerce:queue")
        keys = ("enabled", "pickup", "delivery")
        if any(request.POST.get(key, "") not in ("", "on") for key in keys):
            raise PermissionDenied
        values = {key: request.POST.get(key) == "on" for key in keys}
        if values["enabled"] and not (values["pickup"] or values["delivery"]):
            messages.error(request, "Enable pickup or delivery.")
        elif values["enabled"] and not discovery_policy.eligible(storefront):
            messages.error(request, "Publish an eligible storefront before enabling ordering.")
        else:
            previous = StorefrontOrdering.objects.filter(storefront=storefront).first()
            defaults = {"branch_id": scope.branch_id, **values}
            if previous and previous.branch_id != scope.branch_id:
                defaults["payment_channels"] = default_payment_channels()
                defaults["delivery_origin"] = {}
            enabled_channels = payments.channels(previous) if previous and previous.branch_id == scope.branch_id else default_payment_channels()
            if values["enabled"] and any(values[method] and not any(payments.match_fulfillment(key, method) for key in enabled_channels)
                                         for method in ("pickup", "delivery")):
                messages.error(request, "Configure payment methods for every enabled fulfillment method first.")
                return redirect("customer_portal:storefront" if destination == "storefront" else "commerce:queue")
            row, _ = StorefrontOrdering.objects.update_or_create(storefront=storefront, defaults=defaults)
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
        can_review = store_commerce.visible(request.user, scope, store_commerce.REVIEW)
        payment_owner = business.primary_owner_id == request.user.pk and can_review
        if "document" in request.GET:
            return documents.from_detail(request, order)
        if request.GET:
            if set(request.GET) != {"proof"} or len(request.GET.getlist("proof")) != 1 or not payment_owner:
                raise PermissionDenied
            raw = request.GET["proof"]
            if not raw.isascii() or not raw.isdecimal() or len(raw) > 18:
                raise Http404
            proof = get_object_or_404(TransferProof, pk=int(raw), arrangement__order=order)
            return portal_uploads.serve(proof.proof_key, "order_payments", attachment=True)
        from .posting import payable
        from apps.core import store_pos
        arrangement = payments.arrangement_for(order)
        can_post = (payment_owner and not order.sale_id and payable(order, arrangement)
                    and store_pos.ready() and store_pos.synchronized()
                    and store_pos.permitted(request.user, scope, (store_pos.OPEN, store_pos.CHECKOUT)))
        documents.set_availability(order)
        can_open_receipt = False
        if order.slip_ready and order.sale_id:
            from apps.core import store_sales
            from apps.sales import workspace_receipts
            sale = order.sale
            can_open_receipt = bool(store_sales.enabled() and sale.store_id == scope.branch_id
                                    and sale.warehouse.store_id == scope.branch_id
                                    and workspace_receipts.permitted(request.user, scope, sale))
        return render(request, "commerce/detail.html", {
            "can_open_receipt": can_open_receipt,
            "can_post_order": can_post,
            "preparation_setup_needed": bool(order.preparation == "queued" and not store_fulfillment.synchronized("preparation")),
            "delivery_setup_needed": bool(order.method == "delivery" and store_fulfillment.delivery_enabled(order)
                                          and not store_fulfillment.synchronized("delivery")),
            "can_prepare": store_fulfillment.visible(request.user, scope, "preparation"),
            "can_delivery": store_fulfillment.visible(request.user, scope, "delivery"),
            "order": order, "workspace_revision": scope.revision,
            "can_review": can_review,
            **payments.view_context(order, seller=True, owner=payment_owner),
            **capacity.note_context(order),
            "review_actions": services.review_actions(order),
            "timeline": order.notices.order_by("created_at", "pk"),
        })


@login_required
@never_cache
@require_POST
def review(request, reference):
    payment_action = request.POST.get("operation", "").startswith("payment_")
    fields(request, ("workspace_revision", "operation", "expected", "note", "expected_payment", "attempt",
                     "received_amount", "collection_reference", "actual_receipt", "remittance_key") if payment_action else
           ("workspace_revision", "operation", "expected", "note"))
    with store_commerce.seller_access(request, store_commerce.REVIEW) as (scope, business):
        try:
            note = request.POST.get("note", "")
            if len(note) > 500:
                raise ValidationError("Keep the review note within 500 characters.")
            with transaction.atomic():
                if payment_action:
                    order = get_object_or_404(services.seller_orders(scope).select_for_update(), reference=reference)
                    payments.seller_payment(request.user, scope, order, request.POST, request)
                else:
                    services.review(request.user, scope, reference, operation=request.POST.get("operation"),
                                    expected=request.POST.get("expected"), note=note, request=request)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Request updated.")
    return redirect("commerce:detail", reference=reference)
