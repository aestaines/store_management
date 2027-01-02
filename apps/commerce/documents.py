"""Order-linked dispatch and cash-collection documents, not invoice issuance."""
from uuid import UUID

from django.http import Http404
from django.shortcuts import get_object_or_404, render

from .models import PaymentArrangement


def slip_ready(order):
    return bool(order.kind == "order" and order.method == "delivery"
                and order.price_agreed_at and order.status in ("confirmed", "dispatched", "completed")
                and order.preparation in ("prepared", "")
                and getattr(order, "payment_arrangement", None))


def set_availability(order):
    order.slip_ready = slip_ready(order)
    collection = getattr(order, "driver_cash", None)
    order.ack_ready = bool(order.slip_ready and order.handed_over_at and collection
                           and collection.driver_id == order.driver_id)
    return order


def collection_reference(order):
    # Separate from official sales/invoice numbering; stable for retries.
    return "COD-" + order.reference.hex.upper()


def from_queue(request, rows, *, allow_ack=True):
    if set(request.GET) == {"slip"}:
        key, kind = "slip", "slip"
    elif allow_ack and set(request.GET) == {"acknowledgment"}:
        key, kind = "acknowledgment", "acknowledgment"
    else:
        raise Http404
    if len(request.GET.getlist(key)) != 1:
        raise Http404
    try:
        reference = UUID(request.GET[key])
    except (TypeError, ValueError):
        raise Http404
    order = get_object_or_404(rows.select_related("payment_arrangement", "driver_cash", "driver").prefetch_related("lines"),
                              reference=reference)
    return render_document(request, order, kind)


def from_detail(request, order):
    if set(request.GET) != {"document"} or len(request.GET.getlist("document")) != 1:
        raise Http404
    return render_document(request, order, request.GET["document"])


def render_document(request, order, kind):
    set_availability(order)
    if (kind not in ("slip", "acknowledgment") or not order.slip_ready
            or (kind == "acknowledgment" and not order.ack_ready)):
        raise Http404
    arrangement = order.payment_arrangement
    collection = getattr(order, "driver_cash", None)
    # Document records use the order snapshots, not today's catalogue prices.
    # A previously reported or independently recorded payment must never be
    # presented as needing another cash collection.
    due = (arrangement.method == "cod" and arrangement.status == PaymentArrangement.Status.DUE
           and not collection)
    return render(request, "commerce/order_document.html", {
        "order": order, "arrangement": arrangement, "collection": collection,
        "acknowledgment": kind == "acknowledgment",
        "document_reference": collection.reference if kind == "acknowledgment" else "DLV-" + order.reference.hex.upper(),
        "cash_due": due,
    })
