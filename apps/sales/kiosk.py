"""Anonymous paired menu. Only the regular POS checkout can turn a request into a sale."""
import json
import secrets
import uuid
from datetime import timedelta
from types import SimpleNamespace

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.catalog.business_scope import business_variants
from apps.catalog.menu import revision
from apps.core import store_pos
from .models import KioskDevice, KioskOrder
from .services import SaleError, merge_lines, prepare_lines, _lock_fulfillment
from apps.inventory.models import StockReservation
from .recipes import plan_stock, serving_counts, stock_requirements
from apps.inventory.services import StockError

MODES = ("here", "away")


class DeviceForm(forms.ModelForm):
    class Meta:
        model = KioskDevice
        fields = ("name", "layout", "printing", "paper", "copies", "reset", "modes", "reprint", "active")
        labels = {"name": "Kiosk name", "layout": "Screen layout", "printing": "Order slip",
                  "paper": "Paper width", "reset": "Reset after order", "modes": "Order types",
                  "reprint": "Allow reprint", "active": "Device active"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            widget.attrs["class"] = ("form-check-input" if isinstance(widget, forms.CheckboxInput)
                                     else "form-select" if isinstance(widget, forms.Select) else "form-control")


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def manage(request):
    from .drawers import context
    scope, business = context(request, lock=request.method == "POST")
    devices = KioskDevice.objects.filter(warehouse__store__business_entity=business)
    now = timezone.now()
    invalid = None
    if request.method == "POST":
        if request.POST.get("revision") != scope.revision:
            raise PermissionDenied
        try:
            device = devices.select_for_update().get(pk=uuid.UUID(request.POST.get("device", "")))
        except (ValueError, KioskDevice.DoesNotExist):
            raise PermissionDenied
        if str(device.version) != request.POST.get("version"):
            messages.warning(request, "Settings have changed. Review the latest values.")
            return redirect("sales:kiosk_manage")
        form = DeviceForm(request.POST, instance=device, prefix=str(device.pk))
        if form.is_valid():
            test = request.POST.get("action") == "test"
            device.version += 1
            device.test_until = None
            if test and device.active and not device.pairing_code and device.expires_at > now:
                device.test_until = now + timedelta(seconds=60)
                messages.success(request, "Settings saved. Test queued for the kiosk for one minute. Check its printer.")
            elif test:
                messages.warning(request, "Settings saved. Activate and pair this kiosk before testing.")
            else:
                messages.success(request, "Kiosk settings saved.")
            device.save()
            return redirect("sales:kiosk_manage")
        invalid = form
    rows = []
    for device in devices.select_related("warehouse__store").order_by("warehouse__store__name", "name", "pk"):
        paired = not device.pairing_code and device.expires_at > now
        online = paired and device.seen and device.seen >= now - timedelta(seconds=55)
        form = invalid if invalid and invalid.instance.pk == device.pk else DeviceForm(instance=device, prefix=str(device.pk))
        rows.append((device, form, paired, online))
    return render(request, "sales/kiosk_manage.html", {"devices": rows, "revision": scope.revision, "business": business})


def preferences(device):
    return {field: getattr(device, field) for field in (*DeviceForm.Meta.fields, "version")}


def code():
    return "".join(secrets.choice("23456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(8))


def featured(warehouse):
    from .views import _load_variants
    return business_variants(_load_variants(), warehouse.store.business_entity_id).filter(
        Q(product__made_to_order=True) | Q(stock_levels__warehouse=warehouse),
        product__featured=True, product__is_active=True, is_active=True, measure_mode="",
    ).distinct()


def checked(items, warehouse):
    if not isinstance(items, list) or not 1 <= len(items) <= 40:
        raise SaleError("Choose between 1 and 40 items.")
    for row in items:
        if (not isinstance(row, dict) or type(row.get("variant_id")) is not int
                or not 0 < row["variant_id"] < 2**63 or type(row.get("quantity")) is not int
                or not 1 <= row["quantity"] <= 99 or set(row) - {"variant_id", "quantity", "selection"}):
            raise SaleError("Check your order quantities.")
    variants = featured(warehouse).filter(pk__in=[r["variant_id"] for r in items]).in_bulk()
    if any(r["variant_id"] not in variants for r in items):
        raise SaleError("An item is no longer on this menu. Refresh and try again.")
    lines = [dict(variant=variants[r["variant_id"]], quantity=r["quantity"], selection=r.get("selection"))
             for r in items]
    if len(merge_lines(lines)) != len(lines):
        raise SaleError("Combine matching items first.")
    return lines


def order_qr(reference):
    # Version 1, medium error correction. Encode only the public numeric reference.
    from reportlab.graphics.barcode.qrencoder import QRCode, QRErrorCorrectLevel
    qr = QRCode(1, QRErrorCorrectLevel.M)
    qr.addData(reference)
    qr.make()
    return "".join(f"M{x} {y}h1v1h-1z" for y in range(21) for x in range(21) if qr.isDark(y, x))


def open_orders(warehouse):
    return KioskOrder.objects.filter(device__warehouse=warehouse, sale=None, cancelled_at=None,
                                     created_at__gte=timezone.now() - timedelta(hours=2))


def claimed(order, now):
    return bool(order.claim_terminal_id and order.claim_until and order.claim_until > now)


def verify_claim(order, data, terminal, lease_token):
    if (not claimed(order, timezone.now()) or not terminal or order.claim_terminal_id != terminal.pk
            or str(order.claim_lease) != str(lease_token) or str(order.claim_token) != data.get("kiosk_claim")):
        raise SaleError("Order claim unavailable. Park the order and reload the order before payment.")


def queue(warehouse):
    now = timezone.now()
    rows = []
    for order in open_orders(warehouse).select_related("device", "claim_terminal").order_by("created_at", "pk"):
        rows.append(dict(reference=order.reference, dining=order.dining, total=order.slip.get("total"),
                         device=order.device.name or str(order.device_id)[:8],
                         minutes=int((now - order.created_at).total_seconds() // 60),
                         terminal=order.claim_terminal.code if claimed(order, now) else None))
    return JsonResponse({"orders": rows})


def pending(reference, warehouse, lock=False):
    orders = open_orders(warehouse)
    if lock:
        orders = orders.select_for_update()
    order = orders.filter(reference=str(reference)).first()
    if not order:
        raise SaleError("Order not found, cancelled, already paid or expired. Check the number and branch.")
    return order


def cashier(request, data, warehouse):
    from .views import get_owned_terminal
    if not hasattr(request, "pos_revision") or not store_pos.permitted(
            request.user, request.shift_workspace, (store_pos.OPEN, store_pos.CHECKOUT)):
        raise PermissionDenied
    terminal, error = get_owned_terminal(request, warehouse.store)
    if error:
        return error
    value = str(data.get("code", "")).strip().upper()
    if data["kiosk"] == "pair":
        if not KioskDevice.objects.filter(
                Q(warehouse=None) | Q(warehouse=warehouse), pairing_code=value, active=True,
                expires_at__gt=timezone.now()).update(
                pairing_code=None, warehouse=warehouse, operator=request.user,
                expires_at=timezone.now() + timedelta(hours=12)):
            raise SaleError("Invalid or expired pairing code.")
        return JsonResponse({"ok": True})
    if data["kiosk"] == "queue":
        return queue(warehouse)
    if data["kiosk"] == "cancel":
        if "discard" not in store_pos.held_permissions(request.user, request.shift_workspace):
            raise PermissionDenied
        return cancel_order(request, data, value, warehouse, terminal)
    if data["kiosk"] == "reduce":
        return reduce_order(request, data, value, warehouse, terminal)
    return handle_claim(data, value, warehouse, terminal, request.session["pos_terminal_token"])


@transaction.atomic
def cancel_order(request, data, reference, warehouse, terminal):
    from apps.audit_logs import services as audit
    reason = data.get("reason")
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 160:
        raise SaleError("Enter a cancellation reason of up to 160 characters.")
    order = pending(reference, warehouse, lock=True)
    verify_claim(order, data, terminal, request.session["pos_terminal_token"])
    order.cancelled_by = request.user
    order.cancelled_at = timezone.now()
    order.cancellation_reason = reason.strip()
    order.claim_terminal = order.claim_until = order.claim_token = order.claim_lease = None
    order.save(update_fields=["cancelled_at", "cancelled_by", "cancellation_reason",
                              "claim_terminal", "claim_until", "claim_token", "claim_lease"])
    StockReservation.objects.filter(warehouse=warehouse, reference_type="kiosk",
                                    reference_id=str(order.pk)).delete()
    audit.record(audit.Action.UPDATE, "sales", request=request, instance=order,
                 old={"status": "unpaid"}, new={"status": "cancelled", "reason": order.cancellation_reason},
                 message=f"Kiosk {reference} cancelled at POS {terminal.code}")
    return JsonResponse({"ok": True, "cancelled": reference})


def order_slip(prepared, totals):
    return {"total": str(totals["total"]), "lines": [
        {"name": p["variant"].display_name, "qty": int(p["quantity"]),
         "details": p["customization"], "total": str(p["line_total"])} for p in prepared]}


@transaction.atomic
def reduce_order(request, data, reference, warehouse, terminal):
    from apps.audit_logs import services as audit
    # Match checkout lock ordering. Verify the claim again after waiting.
    snapshot = pending(reference, warehouse)
    lease = request.session["pos_terminal_token"]
    verify_claim(snapshot, data, terminal, lease)
    index, quantity = data.get("index"), data.get("quantity")
    if (type(index) is not int or not 0 <= index < len(snapshot.items) or type(quantity) is not int
            or not 0 <= quantity < snapshot.items[index]["quantity"]):
        raise SaleError("Select an item and reduce its quantity.")
    items = list(snapshot.items)
    if quantity:
        items[index] = dict(items[index], quantity=quantity)
    else:
        items.pop(index)
    if not items:
        raise SaleError("Park the order to keep its last item for later.")
    lines = checked(items, warehouse)
    _lock_fulfillment(lines)
    order = pending(reference, warehouse, lock=True)
    verify_claim(order, data, terminal, lease)
    if order.items != snapshot.items:
        raise SaleError("Order changed. Reload the order.")
    prepared, totals = prepare_lines(warehouse.store, lines, "retail", "", 0, None)
    _, required, ingredients = stock_requirements(prepared, warehouse.store)
    # Only shrink active reservations. Never restart their original 15-minute clock.
    reservations = StockReservation.active().select_for_update().filter(
        warehouse=warehouse, reference_type="kiosk", reference_id=str(order.pk))
    for reservation in reservations:
        if reservation.variant_id not in ingredients:
            reservation.delete()
        elif required[reservation.variant_id] < reservation.quantity:
            reservation.quantity = required[reservation.variant_id]
            reservation.save(update_fields=["quantity"])
    original = order.slip
    order.items = items
    order.slip = order_slip(prepared, totals)
    order.claim_token = uuid.uuid4()
    order.claim_until = timezone.now() + timedelta(minutes=2)
    order.save(update_fields=["items", "slip", "claim_token", "claim_until"])
    audit.record(audit.Action.UPDATE, "sales", request=request, instance=order,
                 old=original, new=order.slip, message=f"Kiosk {reference} reduced at POS {terminal.code}")
    return JsonResponse({"ok": True, "claim": str(order.claim_token)})


@transaction.atomic
def handle_claim(data, value, warehouse, terminal, lease_token):
    from .views import variant_json
    order = pending(value, warehouse, lock=True)
    now = timezone.now()
    action = data["kiosk"]
    if action in ("release", "renew"):
        verify_claim(order, data, terminal, lease_token)
        if action == "release":
            order.claim_terminal = order.claim_until = order.claim_token = order.claim_lease = None
        else:
            order.claim_until = now + timedelta(minutes=2)
        order.save(update_fields=["claim_terminal", "claim_until", "claim_token", "claim_lease"])
        return JsonResponse({"ok": True})
    if claimed(order, now) and (order.claim_terminal_id != terminal.pk or str(order.claim_lease) != str(lease_token)):
        raise SaleError(f"Order already being processed at POS {order.claim_terminal.code}.")
    order.claim_terminal = terminal
    order.claim_token = uuid.uuid4()
    order.claim_lease = lease_token
    order.claim_until = now + timedelta(minutes=2)
    order.save(update_fields=["claim_terminal", "claim_until", "claim_token", "claim_lease"])
    lines = checked(order.items, warehouse)
    return JsonResponse({"ok": True, "claim": str(order.claim_token), "reference": order.reference, "dining": order.dining,
                         "items": [dict(variant_json(line["variant"], warehouse.store, warehouse,
                                                     show_wholesale_price=False),
                                        quantity=line["quantity"], selection=line["selection"]) for line in lines]})


def checkout_order(data, lines, warehouse, price_type, hold_id, *, lock=True, terminal=None, lease_token=None):
    dining = data.get("dining", "")
    reference = data.get("kiosk_reference")
    if not dining and not reference:
        return "", None
    if dining not in MODES or not any(line["variant"].product.featured for line in lines):
        raise SaleError("Choose dine-in or takeout for a featured item.")
    if not reference:
        return dining, None
    order = pending(reference, warehouse, lock=lock)
    if lock:
        verify_claim(order, data, terminal, lease_token)
    original = checked(order.items, warehouse)
    def signature(rows):
        return [(r["variant"].pk, r["quantity"], r.get("selection")) for r in rows]
    if (hold_id or price_type != "retail" or order.dining != dining
            or signature(original) != signature(lines)):
        raise SaleError("Kiosk order changed. Park the order and reload its number.")
    return dining, order


@never_cache
@require_http_methods(["GET", "POST"])
def screen(request):
    if request.user.is_authenticated:
        raise PermissionDenied("Open the kiosk on a separate signed-out device.")
    now = timezone.now()
    device = KioskDevice.objects.select_related("warehouse__store__business_entity", "operator").filter(
        pk=request.session.get("kiosk_device")).first()
    heartbeat = request.method == "POST" and "heartbeat" in request.GET
    if device and not device.active:
        if request.method == "POST":
            return JsonResponse({"error": "Kiosk paused."}, status=403)
        return render(request, "sales/kiosk.html", {"paused": True})
    if not device or device.pairing_code or device.expires_at <= now:
        if request.method == "POST":
            return JsonResponse({"error": "Device pairing expired. Reload the kiosk."}, status=403)
        if not device:
            KioskDevice.objects.filter(warehouse=None, expires_at__lte=now).delete()
            device = KioskDevice.objects.create(pairing_code=code(), expires_at=now + timedelta(minutes=5))
            request.session["kiosk_device"] = str(device.pk)
        elif device.expires_at <= now:
            device.pairing_code = code()
            device.expires_at = now + timedelta(minutes=5)
            device.save(update_fields=["pairing_code", "expires_at"])
        return render(request, "sales/kiosk.html", {"pair": device.pairing_code, "device_id": device.pk.hex[:8]})
    warehouse = device.warehouse
    store = warehouse.store
    scope = SimpleNamespace(branch_id=store.pk, business_id=store.business_entity_id)
    if (not warehouse.is_active or not warehouse.is_default or not store.is_active
            or not store.business_entity.is_active or not device.operator.is_active
            or not store_pos.ready() or not store_pos.synchronized()
            or not store_pos.permitted(device.operator, scope, (store_pos.OPEN, store_pos.CHECKOUT))):
        raise PermissionDenied
    if heartbeat:
        with transaction.atomic():
            current = KioskDevice.objects.select_for_update().get(pk=device.pk)
            test = bool(current.test_until and current.test_until >= now and current.active)
            current.seen = now
            current.test_until = None
            current.save(update_fields=["seen", "test_until"])
        return JsonResponse({"preferences": preferences(current), "test": test})
    if request.method == "GET":
        KioskDevice.objects.filter(pk=device.pk).update(seen=now)
        menu = []
        from apps.catalog.menu import configurable_variants
        for v in configurable_variants(featured(warehouse)).select_related("product__category").order_by("product__name", "pk"):
            photo = v.image or v.product.image
            menu.append(dict(id=v.pk, name=v.display_name, price=str(v.selling_price),
                             category=v.product.category.name, image=photo.url if photo else "",
                             made_to_order=v.product.made_to_order,
                             groups=v.product.menu_groups, revision=revision(v.product.menu_groups)))
        return render(request, "sales/kiosk.html", {
            "store": store, "menu": menu, "key": str(uuid.uuid4()), "device_id": device.pk.hex[:8],
            "preferences": preferences(device)})
    try:
        if len(request.body) > 32768:
            raise SaleError("Order is too large.")
        data = json.loads(request.body)
        if "availability" in request.GET and isinstance(data, dict):
            items = data.get("items", [])
            try:
                cart = [] if items == [] else checked(items, warehouse)
                counts = serving_counts(data.get("targets"), cart, store, warehouse, featured_only=True)
            except (SaleError, StockError):
                return JsonResponse({"error": "Menu changed. Please refresh."}, status=400)
            # Keep ingredient identities and internal stock details off the public display.
            return JsonResponse({"counts": [
                {key: row[key] for key in ("left", "short", "choose") if key in row}
                for row in counts
            ]})
        if not isinstance(data, dict) or data.get("dining") not in MODES:
            raise SaleError("Choose dine-in or takeout.")
        key = uuid.UUID(str(data.get("key")))
        items = data.get("items")
        with transaction.atomic():
            device = KioskDevice.objects.select_for_update().get(pk=device.pk)
            if not device.active or device.pairing_code or device.expires_at <= timezone.now():
                raise PermissionDenied
            order = device.kioskorder_set.filter(request_id=key).first()
            if not order:
                if device.modes not in ("both", data["dining"]):
                    raise SaleError("This order type is unavailable. Choose another option.")
                lines = checked(items, warehouse)
                if device.kioskorder_set.filter(created_at__gte=now - timedelta(minutes=1)).count() >= 10:
                    raise SaleError("Please wait a minute before placing another order.")
                _lock_fulfillment(lines)
                prepared, totals = prepare_lines(store, lines, "retail", "", 0, None)
                try:
                    variants, required = plan_stock(prepared, warehouse, store)
                except StockError:
                    raise SaleError("Not enough stock for this order. Reduce the quantity or ask the cashier.")
                slip = order_slip(prepared, totals)
                for attempt in range(4):
                    try:
                        with transaction.atomic():
                            order = device.kioskorder_set.create(
                                reference=str(10000000 + secrets.randbelow(90000000)), request_id=key,
                                dining=data["dining"], items=items, slip=slip)
                        break
                    except IntegrityError:
                        if attempt == 3:
                            raise SaleError("Unable to issue a number. Please retry.")
                # plan_stock locks ingredient variants until the reservation commits.
                ingredients = {key for row in prepared for key in row["ingredients"]}
                if ingredients:
                    StockReservation.objects.filter(StockReservation.expired_kiosks(), warehouse=warehouse,
                                                    variant_id__in=ingredients).delete()
                    StockReservation.objects.bulk_create([
                        StockReservation(warehouse=warehouse, variant=variants[key], quantity=required[key],
                                         reference_type="kiosk", reference_id=str(order.pk))
                        for key in sorted(ingredients)
                    ])
            elif order.cancelled_at:
                raise SaleError("This order was cancelled. Start a new order.")
            elif order.items != items or order.dining != data["dining"]:
                raise SaleError("Order already sent. Start a new order.")
        reservation = StockReservation.active().filter(
            warehouse=warehouse, reference_type="kiosk", reference_id=str(order.pk)).first()
        until = (timezone.localtime(reservation.created_at + timedelta(minutes=StockReservation.KIOSK_MINUTES))
                 .strftime("%H:%M") if reservation else None)
        return JsonResponse({"reference": order.reference, "qr": order_qr(order.reference),
                             "dining": order.dining, "slip": order.slip,
                             "reserved_until": until,
                             "time": timezone.localtime(order.created_at).strftime("%Y-%m-%d %H:%M"),
                             "preferences": preferences(device)})
    except SaleError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except (ValueError, TypeError, RecursionError):
        return JsonResponse({"error": "Invalid order."}, status=400)
