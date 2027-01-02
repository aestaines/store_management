"""Foreground, explicitly enabled, order-specific driver GPS.

Only the latest location is kept, not a route history. A stale GPS position is
never presented as live. The delivery view authenticates branch and assignment.
"""
from datetime import timedelta
from math import asin, cos, radians, sin, sqrt
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.utils import timezone


def coordinates(latitude, longitude):
    if latitude in (None, "") and longitude in (None, ""):
        return {}
    try:
        if len(str(latitude)) > 20 or len(str(longitude)) > 20:
            raise ValueError
        lat, lng = Decimal(str(latitude)), Decimal(str(longitude))
        if not lat.is_finite() or not lng.is_finite() or not -90 <= lat <= 90 or not -180 <= lng <= 180:
            raise ValueError
        return {"lat": str(lat.quantize(Decimal(".000001"))), "lng": str(lng.quantize(Decimal(".000001")))}
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError("Enter both valid latitude and longitude coordinates.") from None


def active(order, now=None):
    now = now or timezone.now()
    return bool(order.status == "dispatched" and order.method == "delivery" and not order.handed_over_at
                and order.driver_tracking_key and order.driver_location_at
                and order.driver_location_at >= now - timedelta(minutes=2))


def movement(previous, point, accuracy):
    """A GPS displacement estimate, not a guarantee that the driver is driving."""
    try:
        old_accuracy = float(previous["accuracy"])
        if max(old_accuracy, float(accuracy)) > 50:
            return "unknown"
        lat1, lat2 = radians(float(previous["lat"])), radians(float(point["lat"]))
        lng = radians(float(point["lng"]) - float(previous["lng"]))
        a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin(lng / 2) ** 2
        distance = 12742000 * asin(min(1, sqrt(max(0, a))))
        return "moving" if distance > max(10, old_accuracy + float(accuracy)) else "stationary"
    except (KeyError, ValueError, TypeError, OverflowError):
        return "unknown"


def public_state(order):
    sharing = active(order)
    return {"active": sharing, "driver": order.driver_location if sharing else {},
            "updated": order.driver_location_at.isoformat() if sharing else None,
            "motion": order.driver_location.get("motion", "unknown") if sharing else "offline",
            "started": order.driver_started_at.isoformat() if order.driver_started_at else None,
            "origin": order.delivery_origin, "destination": order.delivery_destination}


def clear(order):
    order.driver_location = {}
    order.driver_location_at = None
    order.driver_tracking_key = None


def update(order, operation, data):
    if order.status != "dispatched" or order.method != "delivery" or order.handed_over_at:
        raise ValidationError("Tracking is only available for an active assigned delivery.")
    now = timezone.now()
    if operation != "track_start" and (not order.driver_tracking_key or str(order.driver_tracking_key) != data.get("tracking_key")):
        raise ValidationError("The tracking session changed. Start sharing again.")
    if operation == "track_stop":
        clear(order)
    else:
        if operation == "track_update" and not active(order, now):
            raise ValidationError("Location sharing expired. Start sharing again.")
        point = coordinates(data.get("latitude"), data.get("longitude"))
        if not point:
            raise ValidationError("A valid driver position is required.")
        try:
            accuracy = Decimal(str(data.get("accuracy")))
            if not accuracy.is_finite() or not 0 <= accuracy <= 100000:
                raise ValueError
        except (InvalidOperation, ValueError, TypeError):
            raise ValidationError("Invalid location accuracy.") from None
        if operation == "track_update" and order.driver_location_at > now - timedelta(seconds=5):
            return public_state(order)
        if operation == "track_start":
            order.driver_tracking_key = uuid4()
        motion = movement(order.driver_location, point, accuracy) if operation == "track_update" else "unknown"
        order.driver_location = {**point, "accuracy": str(accuracy.quantize(Decimal("1"))), "motion": motion}
        order.driver_location_at = now
    order.save(update_fields=["driver_location", "driver_location_at", "driver_tracking_key", "updated_at"])
    state = public_state(order)
    if operation == "track_start":
        state["tracking_key"] = str(order.driver_tracking_key)
    return state
