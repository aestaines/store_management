"""Order preparation and physical handover are not financial transactions."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone
from apps.audit_logs import services as audit
from apps.core import store_fulfillment
from apps.accounts.models import User, UserStoreAssignment
from apps.customers import portal_uploads
from . import payments, tracking

def change_preparation(order, actor, expected, operation, request, *, can_override=False, note=""):
    """Called inside the authorized transaction with the order row locked."""
    if order.status != "confirmed" or order.preparation != expected:
        raise ValidationError("Order preparation changed. Refresh the queue.")
    previous = {"preparation": order.preparation, "preparing_by": order.preparing_by_id}
    note = note.strip()
    if len(note) > 500:
        raise ValidationError("Keep the release reason within 500 characters.")
    if operation == "start" and (order.preparation == "queued" or
            (order.preparation == "preparing" and not order.preparing_by_id)):
        order.preparation = "preparing"
        order.preparing_by, order.preparing_at = actor, timezone.now()
    elif operation == "prepared" and order.preparation == "preparing":
        if order.preparing_by_id != actor.pk:
            raise ValidationError("Only the personnel assigned to this order can mark it prepared.")
        order.preparation = "prepared"
        order.prepared_by, order.prepared_at = actor, timezone.now()
    elif operation == "release" and order.preparation == "preparing":
        if order.preparing_by_id != actor.pk:
            if not can_override:
                raise ValidationError("Only the assigned personnel or business owner can release this order.")
            if not note:
                raise ValidationError("Enter a reason to release another worker's order.")
        order.preparation = "queued"
        order.preparing_by, order.preparing_at = None, None
    else:
        raise ValidationError("This preparation action is unavailable. Refresh the queue.")
    order.save(update_fields=["preparation", "preparing_by", "preparing_at", "prepared_at", "prepared_by", "updated_at"])
    if order.preparation in ("preparing", "prepared"):
        payments.event(order, order.preparation)
    audit.record(audit.Action.UPDATE, "commerce", request=request, instance=order,
                 old=previous, new={"preparation": order.preparation, "preparing_by": order.preparing_by_id,
                                    "reason": note}, message="Online preparation " + operation)


def handover(order, actor, note, request, *, upload=None):
    if order.status != ("dispatched" if order.method == "delivery" else "ready") or order.handed_over_at:
        raise ValidationError("This order is not awaiting physical handover.")
    if len(note) > 500:
        raise ValidationError("Keep the handover note within 500 characters.")
    if order.method == "delivery" and order.delivery_proof_required and not upload:
        raise ValidationError("Capture a customer-approved delivery photo before confirming handover.")
    key = None
    if upload:
        if order.method != "delivery":
            raise ValidationError("Delivery proof is only applicable to delivery orders.")
        data, extension = portal_uploads.validated(upload, allow_pdf=False)
        key = portal_uploads.save("order_delivery", data, extension)
    try:
        order.handed_over_at, order.handed_over_by, order.handover_note = timezone.now(), actor, note.strip()
        if key:
            order.delivery_proof_key = key
        tracking.clear(order)
        order.save(update_fields=["handed_over_at", "handed_over_by", "handover_note", "delivery_proof_key",
                                  "driver_tracking_key", "driver_location", "driver_location_at", "updated_at"])
        payments.event(order, "delivered" if order.method == "delivery" else "picked_up")
        audit.record(audit.Action.UPDATE, "commerce", request=request, instance=order,
                     new={"handover": order.status, "photo_evidence": bool(key)},
                     message="Physical handover confirmed; no payment recorded")
    except Exception:
        if key:
            portal_uploads.storage().delete(key)
        raise


def drivers(scope, business):
    ids = UserStoreAssignment.objects.filter(store_id=scope.branch_id, is_active=True).values_list("user_id", flat=True)
    # The primary owner may also act as driver in a one-person business.
    from django.db.models import Q
    candidates = User.objects.filter(Q(pk__in=ids) | Q(pk=business.primary_owner_id), is_active=True,
                                     is_superuser=False).order_by("first_name", "last_name", "username")
    return [u for u in candidates if store_fulfillment.visible(u, scope, "delivery", "deliver")]

def assign(order, actor, driver, request):
    if order.method != "delivery" or order.status != "confirmed" or order.handed_over_at:
        raise ValidationError("Drivers can only be assigned before dispatch.")
    order.driver, order.driver_assigned_by, order.driver_assigned_at = driver, actor, timezone.now()
    order.save(update_fields=["driver", "driver_assigned_by", "driver_assigned_at", "updated_at"])
    audit.record(audit.Action.UPDATE, "commerce", request=request, instance=order,
                 new={"driver": driver.pk}, message="Online order driver assigned")
