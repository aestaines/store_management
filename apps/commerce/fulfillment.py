"""Order preparation and physical handover are not financial transactions."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone
from apps.audit_logs import services as audit
from apps.core import store_fulfillment
from apps.accounts.models import User, UserStoreAssignment
from . import payments

def change_preparation(order, actor, expected, operation, request):
    if order.status != "confirmed" or order.preparation != expected:
        raise ValidationError("Order preparation changed. Refresh the queue.")
    transition = {"start": ("queued", "preparing"), "prepared": ("preparing", "prepared")}
    if operation not in transition or transition[operation][0] != order.preparation:
        raise ValidationError("This preparation action is unavailable.")
    order.preparation = transition[operation][1]
    if order.preparation == "prepared":
        order.prepared_by, order.prepared_at = actor, timezone.now()
    order.save(update_fields=["preparation", "prepared_at", "prepared_by", "updated_at"])
    payments.event(order, order.preparation)
    audit.record(audit.Action.UPDATE, "commerce", request=request, instance=order,
                 new={"preparation": order.preparation}, message="Online preparation updated")

def handover(order, actor, note, request):
    if order.status != ("dispatched" if order.method == "delivery" else "ready") or order.handed_over_at:
        raise ValidationError("This order is not awaiting physical handover.")
    if len(note) > 500:
        raise ValidationError("Keep the handover note within 500 characters.")
    order.handed_over_at, order.handed_over_by, order.handover_note = timezone.now(), actor, note.strip()
    order.save(update_fields=["handed_over_at", "handed_over_by", "handover_note", "updated_at"])
    payments.event(order, "delivered" if order.method == "delivery" else "picked_up")
    audit.record(audit.Action.UPDATE, "commerce", request=request, instance=order,
                 new={"handover": order.status}, message="Physical handover confirmed; no payment recorded")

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
