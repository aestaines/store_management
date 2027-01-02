"""Buyer-facing fulfillment milestones; never infer payment from delivery."""
from .models import OrderRequest


def order_progress(order, timeline):
    events = {event.status: event.created_at for event in timeline}
    stopped = order.status in ("rejected", "cancelled")
    if order.kind == OrderRequest.Kind.RFQ:
        stages = [("submitted", "Request sent", "Your quotation request was sent to the business."),
                  ("review", "Seller review", "The seller reviews your product selections and quantities.")]
        current = 1 if order.status == "review" or "review" in events else 0
        next_text = ("Wait for the seller to review your request." if current == 0
                     else "Wait for the seller's quotation or response.")
    else:
        delivery = order.method == OrderRequest.Method.DELIVERY
        stages = [
            ("submitted", "Order placed", "The business has received your order."),
            ("confirmed", "Confirmed", "The seller has accepted your order."),
            ("preparing", "Preparing", "The team is preparing or packing your items."),
            ("prepared", "Prepared", "Your items are prepared for fulfillment."),
            ("dispatched" if delivery else "ready", "Out for delivery" if delivery else "Ready for pickup",
             "Your order is on its way." if delivery else "Your order is ready at the store."),
            ("delivered" if delivery else "picked_up", "Delivered" if delivery else "Picked up",
             "Physical handover has been recorded."),
            ("completed", "Completed", "The business has closed the order."),
        ]
        current = 0
        if order.status == "confirmed":
            current = {"queued": 1, "preparing": 2, "prepared": 3}.get(order.preparation, 1)
        elif order.status in ("ready", "dispatched"):
            current = 5 if order.handed_over_at else 4
        elif order.status == "completed":
            current = 6
        next_text = {
            0: "Wait for the seller to confirm your order.",
            1: "The preparation team will claim your order.",
            2: "The team will finish preparing your items.",
            3: "The seller will arrange dispatch." if delivery else "The seller will mark the order ready for pickup.",
            4: "Wait for your delivery to arrive." if delivery else "Collect your order at the store.",
            5: "The seller will finalize the order. Check payment status separately.",
            6: "Order complete. Check the payment details below.",
        }[current]
    if stopped:
        next_text = "This request is no longer being processed."
    steps = []
    for i, (key, label, description) in enumerate(stages):
        if stopped:
            # Do not mark unrecorded milestones as reached for a stopped request.
            state = "done" if key in events or key == "submitted" else "upcoming"
        elif i < current or order.status == "completed":
            state = "done"
        elif i == current:
            state = "current"
        else:
            state = "upcoming"
        timestamp = events.get(key)
        if key == "submitted":
            timestamp = order.created_at
        elif key == "preparing":
            timestamp = order.preparing_at or (timestamp if state == "done" else None)
        elif key == "prepared":
            timestamp = order.prepared_at or timestamp
        elif key in ("delivered", "picked_up"):
            timestamp = order.handed_over_at or timestamp
        if state == "upcoming":
            timestamp = None
        # Older fulfilled orders can predate the tracked preparation/handover steps.
        if state == "done" and not timestamp and key in ("preparing", "prepared", "delivered", "picked_up"):
            if (key in ("preparing", "prepared") and not order.preparation) or key in ("delivered", "picked_up"):
                state = "unrecorded"
        steps.append({"label": label, "description": description, "state": state, "timestamp": timestamp})
    status = order.get_status_display()
    if order.status == "review":
        next_text = ("The seller is reviewing your quotation request." if order.kind == OrderRequest.Kind.RFQ
                     else "The seller is reviewing your order before confirming it.")
    if order.status == "confirmed" and order.preparation:
        status = order.get_preparation_display() if order.preparation != "queued" else "Confirmed · awaiting preparation"
    elif order.status in ("dispatched", "ready") and order.handed_over_at:
        status = "Delivered" if order.method == "delivery" else "Picked up"
    return {"steps": steps, "status": status, "next": next_text,
            "stopped": stopped, "complete": order.status == "completed",
            "description": None if stopped else stages[current][2]}
