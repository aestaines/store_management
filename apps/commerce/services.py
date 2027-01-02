"""Coordinated, tenant-scoped cart, order and stock-reservation services."""
from contextlib import contextmanager
from decimal import Decimal
import re
import json
import hashlib
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.signing import Signer
from django.db.models import CharField, Q, Value
from django.db.models.functions import Cast, Lower, Replace
from django.utils.crypto import constant_time_compare
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.catalog import menu
from apps.core.action_registry import COMMERCE
from apps.core.runtime_module_security import coordinated_runtime_transaction
from apps.core.notices import notify_business
from apps.customers import discovery_policy
from . import forms, policy, payments, capacity, tracking
from .models import Cart, CartLine, OrderRequest, OrderLine, OrderNotice

MAX_LINES = 100
MAX_QUANTITY = Decimal("1000000")


def cart_rows(actor, storefront):
    return Cart.objects.filter(buyer_id=actor.pk, storefront=storefront, branch_id=storefront.branch_id)


def cart_count(actor, storefront):
    return CartLine.objects.filter(cart__in=cart_rows(actor, storefront)).count()


@contextmanager
def buyer_transaction(actor, storefront_id):
    policy.buyer(actor)
    initial = policy.buyer_storefront(storefront_id)
    with coordinated_runtime_transaction(initial.business_id, (COMMERCE,)) as business:
        row = policy.buyer_storefront(storefront_id)
        if row.business_id != business.pk:
            raise PermissionDenied
        settings_row, connection = policy.require_ordering(actor, row)
        yield row, settings_row, connection


def quantity(raw, unit):
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,3})?", raw, flags=re.ASCII):
        raise ValidationError("Enter a positive quantity with up to three decimal places.")
    value = Decimal(raw)
    if not 0 < value <= MAX_QUANTITY:
        raise ValidationError("Quantity must be between 0.001 and 1,000,000.")
    if not unit.allow_decimal and value != value.to_integral_value():
        raise ValidationError("This selling unit requires whole quantities.")
    return value


def valid_quantity(value, unit):
    return quantity(format(value, "f"), unit)


def rotate(cart):
    cart.revision = uuid4()
    cart.save(update_fields=["revision", "updated_at"])


def reference_price(item, request_kind):
    """Use exactly the same buyer-visible price policy in cart and request snapshots."""
    if item["trade"] is not None:
        return item["trade"], OrderLine.PriceKind.TRADE
    if item["retail"] is not None:
        return item["retail"], OrderLine.PriceKind.RETAIL
    return None, OrderLine.PriceKind.QUOTE


def price_options(item, qty):
    options = []
    for kind in (OrderRequest.Kind.RFQ, OrderRequest.Kind.ORDER):
        price, price_kind = reference_price(item, kind)
        invalid = price is not None and price < 0
        options.append({
            "kind": kind, "price": None if invalid else price, "invalid": invalid,
            "label": price_kind.label, "subtotal": None if invalid or price is None else
            (qty * price).quantize(Decimal("0.01")),
        })
    return options


def read_menu_selection(product, menu_revision, menu_choices):
    """Translate native form radio/checkbox values into validated POS-style picks."""
    if menu_revision is None and not menu_choices:
        selection = None
    else:
        groups = product.menu_groups
        if (not isinstance(menu_revision, str) or not isinstance(menu_choices, list)
                or len(menu_choices) > 60 or not groups):
            raise ValidationError("Review the current product options.")
        picks = [[] for _ in groups]
        for raw in menu_choices:
            if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,2}:[0-9]{1,2}", raw, re.ASCII):
                raise ValidationError("Invalid product option.")
            group, choice = map(int, raw.split(":"))
            if group >= len(groups):
                raise ValidationError("Invalid product option.")
            picks[group].append(choice)
        selection = {"revision": menu_revision, "picks": [sorted(values) for values in picks]}
    selection, key, _, _ = checked_menu_selection(product, selection or {})
    return selection, key


def checked_menu_selection(product, selection):
    """Validate persisted choices against the current shared menu; never trust client prices."""
    if not isinstance(selection, dict) or (selection and set(selection) != {"revision", "picks"}):
        raise ValidationError("Invalid product options.")
    try:
        _, extra, label = menu.validate_selection(product, selection or None)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    key = hashlib.sha256(json.dumps(selection, sort_keys=True, separators=(",", ":")).encode()).hexdigest() if selection else ""
    return selection, key, extra, label


def menu_price(item, extra):
    """Honor listing visibility: a hidden base price stays hidden, even with extras."""
    for mode in ("retail", "trade"):
        if item[mode] is not None:
            price = item[mode] + extra
            if price < 0 or price > Decimal("999999999999.99"):
                raise ValidationError("Invalid product price.")
            item[mode] = price
    return item


def cart_items(actor, storefront, cart, *, include_capacity=True):
    """Reproject current listings and validate stored quantity/unit; no stale price disclosure."""
    lines = list(cart.lines.order_by("pk"))
    listings = {row.pk: row for row in discovery_policy.listings(storefront).filter(
        pk__in=[line.listing_id for line in lines])}
    trade = discovery_policy.approved_trade(actor, storefront)
    result = []
    for line in lines:
        listing = listings.get(line.listing_id)
        item = None
        if listing:
            unit = listing.variant.product.unit_for_sale
            if line.selling_unit_id == unit.pk:
                try:
                    valid_quantity(line.quantity, unit)
                    _, key, extra, label = checked_menu_selection(listing.variant.product, line.menu_selection)
                    if key != line.menu_key:
                        raise ValidationError("Product choices changed.")
                    projected = menu_price(discovery_policy.project(listing, trade), extra)
                except ValidationError:
                    pass
                else:
                    item = projected
                    item["menu_label"] = label
                    item["step"] = capacity.quantity_string(capacity.step(listing.variant))
        result.append({
            "line": line, "item": item, "listing": listing,
            "prices": price_options(item, line.quantity) if item else [],
            "can_decrease": line.quantity > 1,
            "can_increase": line.quantity + 1 <= MAX_QUANTITY,
        })
    return capacity.cart_capacity(result, capacity.location(storefront.branch)) if include_capacity else result


def view_cart(actor, storefront):
    cart = cart_rows(actor, storefront).first()
    return (cart, cart_items(actor, storefront, cart)) if cart else (None, [])


def requires_tax_quote(row, branch):
    return bool(row["item"] and branch and not branch.prices_include_tax and branch.vat_rate > 0
                and row["listing"].variant.product.tax_type == "vat")


def orderable_selected(lines, branch):
    """Keep only already-selected lines that can be ordered together at full quantity.

    This is an advisory cart selection, never a stock reservation or a price
    agreement. Respect cart order for shared recipe ingredients; the buyer
    reviews the resulting selection before placing the order.
    """
    candidates = []
    for row in lines:
        if not row["line"].selected or not row["item"] or requires_tax_quote(row, branch):
            continue
        price, _ = reference_price(row["item"], OrderRequest.Kind.ORDER)
        if price is not None and price >= 0:
            candidates.append(row)
    return capacity.orderable_line_ids(candidates, capacity.location(branch))


def summarize_cart(lines, branch=None):
    selected = [row for row in lines if row["line"].selected]
    available = [row for row in lines if row["item"]]
    unavailable = sum(not row["item"] for row in selected)
    summaries = []
    for kind in (OrderRequest.Kind.RFQ, OrderRequest.Kind.ORDER):
        is_order = kind == OrderRequest.Kind.ORDER
        prices = [price for row in selected for price in row["prices"] if price["kind"] == kind]
        invalid = sum(price["invalid"] for price in prices)
        shortage = sum(bool(row.get("stock_short")) for row in selected) if is_order else 0
        pending = sum(price["price"] is None and not price["invalid"] for price in prices)
        known = [price["subtotal"] for price in prices if price["subtotal"] is not None]
        total = sum(known, Decimal("0.00"))
        blockers = []
        if not selected:
            blockers.append({"message": "Switch on at least one product."})
        for row in selected:
            line, item = row["line"], row["item"]
            name = item["name"] if item else "Unavailable item"
            if item and item["menu_label"]:
                name += " · " + item["menu_label"]
            if not item:
                reason = "Product or options changed. Switch off or remove this item."
            else:
                price, _ = reference_price(item, kind)
                if price is not None and price < 0:
                    reason = "Price is unavailable. Contact the seller or switch off this item."
                elif is_order and price is None:
                    reason = "Price on request. Choose quotation or switch off this item."
                elif is_order and requires_tax_quote(row, branch):
                    reason = "Tax-inclusive price must be confirmed by the seller. Request a quotation."
                elif is_order and row.get("stock_short"):
                    cap = row["available_quantity"]
                    reason = (row.get("stock_reason") or
                              f"Requested {capacity.quantity_string(line.quantity)} {item['unit']}; only {capacity.quantity_string(cap)} available.")
                    reason += " Reduce the quantity or switch off." if cap > 0 else " Switch off or request a quotation."
                elif is_order and line.quantity % capacity.step(row["listing"].variant):
                    reason = "Quantity is not valid for this selling unit. Correct the quantity."
                else:
                    continue
            blockers.append({"name": name, "message": reason, "line_id": line.pk})
        if is_order and selected and not blockers and total <= 0:
            blockers.append({"message": "A regular order must have a positive total. Request a quotation."})
        summaries.append({
            "kind": kind, "known_total": total,
            "known_count": len(known), "pending_count": pending, "invalid_count": invalid,
            "unavailable_count": unavailable, "shortage_count": shortage,
            "blocked": bool(blockers), "blockers": blockers,
        })
    ready_ids = orderable_selected(lines, branch) if branch and selected and summaries[1]["blocked"] else []
    return {
        "selected_count": len(selected), "total_count": len(lines), "available_count": len(available),
        "all_selected": bool(available) and len(selected) == len(available) and not unavailable,
        "summaries": summaries, "rfq_blocked": summaries[0]["blocked"],
        "order_blocked": summaries[1]["blocked"],
        "can_keep_orderable": bool(ready_ids and len(ready_ids) < len(selected)),
        "orderable_count": len(ready_ids),
    }


def order_price_token(actor, storefront, cart, rows):
    """Bind agreement to exactly the displayed selected lines, prices and currency."""
    if not cart:
        return ""
    values = []
    for row in rows:
        if not row["line"].selected:
            continue
        item = row["item"]
        price, kind = reference_price(item, OrderRequest.Kind.ORDER) if item else (None, None)
        values.append([row["line"].listing_id, str(row["line"].quantity), row["line"].selling_unit_id,
                       item["name"] if item else None, item["unit"] if item else None,
                       item["size"] if item else None, item["color"] if item else None,
                       row["line"].menu_key, item["menu_label"] if item else None,
                       str(price) if price is not None else None, kind])
    payload = [actor.pk, storefront.pk, storefront.branch_id, storefront.branch.currency_symbol,
               str(cart.revision), values]
    return Signer(salt="commerce-order-price-v1").signature(json.dumps(payload, separators=(",", ":")))


def notice(order):
    OrderNotice.objects.get_or_create(order=order, status=order.status)


def buyer_notices(actor):
    return OrderNotice.objects.filter(order__buyer_id=actor.pk)


def change_cart(actor, storefront_id, *, listing_id, operation, raw_quantity, revision=None, selected=None,
                line_id=None, menu_revision=None, menu_choices=None):
    with buyer_transaction(actor, storefront_id) as (storefront, settings_row, connection):
        if operation not in {"add", "set", "remove", "increment", "decrement", "select", "select_all", "select_orderable"}:
            raise ValidationError("Invalid cart operation.")
        if operation in {"select", "select_all"}:
            if selected not in ("0", "1"):
                raise ValidationError("Choose on or off for the cart selection.")
        elif selected is not None:
            raise ValidationError("Invalid cart selection.")
        if operation != "add" and (menu_revision is not None or menu_choices):
            raise ValidationError("Remove and re-add an item to change its options.")
        cart = cart_rows(actor, storefront).select_for_update().first()
        if operation != "add" and (not cart or str(cart.revision) != revision):
            raise ValidationError("Your cart changed. Refresh and try again.")
        current = None
        if operation not in {"add", "select_all", "select_orderable"}:
            # Legacy clients can address a listing only when it has a single line.
            # All new cart controls address the exact scoped cart line.
            matches = cart.lines.filter(pk=line_id) if line_id is not None else cart.lines.filter(listing_id=listing_id)
            candidates = list(matches[:2])
            if len(candidates) != 1:
                raise ValidationError("That cart line is missing or ambiguous. Refresh and try again.")
            current = candidates[0]
        if operation == "remove":
            current.delete()
            rotate(cart)
            return cart.lines.count()
        if operation == "select_orderable":
            rows = cart_items(actor, storefront, cart)
            keep = orderable_selected(rows, storefront.branch)
            if not keep:
                raise ValidationError("None of the selected items can be ordered at their current quantities. Review the cart or request a quotation.")
            cart.lines.filter(selected=True).exclude(pk__in=keep).update(selected=False)
            rotate(cart)
            return cart.lines.count()
        if operation in {"select", "select_all"}:
            rows = cart_items(actor, storefront, cart)
            eligible = {row["line"].pk for row in rows if row["item"]}
            if operation == "select_all":
                cart.lines.update(selected=False)
                if selected == "1":
                    cart.lines.filter(pk__in=eligible).update(selected=True)
            else:
                if selected == "1" and current.pk not in eligible:
                    raise ValidationError("That item is no longer available.")
                current.selected = selected == "1"
                current.save(update_fields=["selected"])
            rotate(cart)
            return cart.lines.count()
        listing = get_object_or_404(discovery_policy.listings(storefront), pk=current.listing_id if current else listing_id)
        product = listing.variant.product
        unit = product.unit_for_sale
        if operation == "add":
            selection, key = read_menu_selection(product, menu_revision, menu_choices or [])
            if not cart:
                cart = Cart.objects.create(buyer=actor, storefront=storefront, branch_id=storefront.branch_id)
            current = cart.lines.filter(listing=listing, menu_key=key).first()
        else:
            selection, key, _, _ = checked_menu_selection(product, current.menu_selection)
            if key != current.menu_key:
                raise ValidationError("Product choices changed. Remove this item and add it again.")
        # Reject overflows/invalid prices now as well as at request submission.
        _, _, extra, _ = checked_menu_selection(product, selection)
        projected = menu_price(discovery_policy.project(listing, discovery_policy.approved_trade(actor, storefront)), extra)
        if operation in {"increment", "decrement"}:
            delta = Decimal("1") if operation == "increment" else Decimal("-1")
            qty = valid_quantity(current.quantity + delta, unit)
        else:
            qty = quantity(raw_quantity, unit)
        if current and operation == "add":
            qty = valid_quantity(current.quantity + qty, unit)
        if (projected["retail"] is not None or projected["trade"] is not None) and (not current or qty > current.quantity):
            maximum = capacity.add_capacity(actor, storefront, listing.variant, selection, listing.pk,
                                            exclude_line=current.pk if current else None)
            if qty > maximum or qty % capacity.step(listing.variant):
                raise ValidationError(f"Only {capacity.quantity_string(maximum)} {unit.abbreviation} available for this configuration. Reduce your quantity.")
        if current:
            if current.selling_unit_id != unit.pk:
                raise ValidationError("The selling unit changed. Remove this item and add it again.")
            current.quantity = qty
            current.save(update_fields=["quantity"])
        elif operation != "add":
            raise ValidationError("That item is not in your cart.")
        else:
            if cart.lines.count() >= MAX_LINES:
                raise ValidationError("A request can contain at most 100 different product configurations.")
            CartLine.objects.create(cart=cart, listing=listing, quantity=qty, selling_unit_id=unit.pk,
                                    menu_selection=selection, menu_key=key)
        rotate(cart)
        return cart.lines.count()


def submit(actor, storefront_id, data, request=None):
    """Consume one cart revision; a duplicate submission returns the same request."""
    from uuid import UUID
    try:
        token = UUID(str(data.get("revision", "")))
    except (ValueError, AttributeError, TypeError):
        raise ValidationError("Reopen your cart before submitting.")
    with buyer_transaction(actor, storefront_id) as (storefront, settings_row, connection):
        previous = OrderRequest.objects.filter(submission_key=token, buyer=actor, storefront=storefront,
                                               branch_id=storefront.branch_id).first()
        if previous:
            return previous, False
        form = forms.SubmitForm(data, settings_row=settings_row, connection=connection)
        if not form.is_valid():
            raise ValidationError(" ".join(str(error) for errors in form.errors.values() for error in errors))
        values = form.cleaned_data
        cart = cart_rows(actor, storefront).select_for_update().first()
        if not cart or cart.revision != token:
            raise ValidationError("Your cart changed. Reopen it before submitting.")
        rows = cart_items(actor, storefront, cart)
        selected = [row for row in rows if row["line"].selected]
        if not 1 <= len(selected) <= MAX_LINES:
            raise ValidationError("Select at least one product and at most 100 product lines.")
        snapshots = []
        for row in selected:
            line, item, listing = row["line"], row["item"], row["listing"]
            if not item:
                raise ValidationError("A selected item is no longer available or its selling unit or options changed. Switch it off or remove it before submitting.")
            price, kind = reference_price(item, values["kind"])
            if values["kind"] == OrderRequest.Kind.ORDER and price is None:
                raise ValidationError("Selected price-on-request products require a quotation. Switch them off for a regular order.")
            if price is not None and price < 0:
                raise ValidationError("An item has an invalid price. Contact the seller.")
            snapshots.append(dict(variant=listing.variant, name=item["name"], size=item["size"], color=item["color"], unit=item["unit"], quantity=line.quantity,
                                  reference_price=price, price_kind=kind, menu_selection=line.menu_selection,
                                  menu_key=line.menu_key, menu_label=item["menu_label"]))
        if values["kind"] == OrderRequest.Kind.ORDER and not constant_time_compare(
                values["price_token"], order_price_token(actor, storefront, cart, rows)):
            raise ValidationError("Product prices or selection changed. Review the cart and agree to the current prices.")
        order = OrderRequest.objects.create(
            submission_key=token, buyer=actor, storefront=storefront, business_id=storefront.business_id,
            branch_id=storefront.branch_id, relationship=connection, customer=connection.customer if connection else None,
            storefront_name=storefront.display_name, branch_name=storefront.branch.name[:150],
            customer_name=(connection.customer.name if connection else actor.display_name)[:150], currency=storefront.branch.currency_symbol,
            kind=values["kind"], method=values["method"], requested_date=values["requested_date"],
            price_agreed_at=timezone.now() if values["kind"] == OrderRequest.Kind.ORDER else None,
            contact=values["contact"], address=values["address"], note=values["note"],
            delivery_origin=settings_row.delivery_origin if values["method"] == "delivery" else {},
            delivery_destination=values.get("delivery_destination", {}),
        )
        if order.kind == OrderRequest.Kind.ORDER:
            # No new charge may be introduced at POS after the buyer agrees to price.
            if not order.branch.prices_include_tax and order.branch.vat_rate > 0 and any(
                    item["variant"].product.tax_type == "vat" for item in snapshots):
                raise ValidationError("This storefront uses tax-exclusive prices. Ask the seller for a quotation including tax.")
            if payments.payable_amount(snapshots) <= 0:
                raise ValidationError("A regular order must have a positive product total. Request a quotation.")
            capacity.reserve(order, snapshots)
        payments.create_arrangement(order, settings_row, connection, values["payment_method"], snapshots)
        OrderLine.objects.bulk_create([OrderLine(order=order, **item) for item in snapshots])
        cart.lines.filter(pk__in=[row["line"].pk for row in selected]).delete()
        rotate(cart)
        notice(order)
        audit.record(audit.Action.CREATE, "commerce", request=request, user=actor, instance=order,
                     new={"kind": order.kind, "status": order.status, "lines": len(snapshots)},
                     message="Online order request submitted")
        notify_business(storefront.business, "commerce", "New online order request",
                        f"{order.number} · {order.get_kind_display()} · {len(snapshots)} product line(s) · {order.branch_name}")
        return order, True


def buyer_orders(actor):
    return OrderRequest.objects.filter(buyer_id=actor.pk)


def seller_orders(scope):
    # Historical snapshots remain in the original branch, even if the storefront changes branch.
    return OrderRequest.objects.filter(business_id=scope.business_id, branch_id=scope.branch_id,
                                       storefront__business_id=scope.business_id,
                                       branch__business_entity_id=scope.business_id)


def search_seller_orders(rows, query):
    """Match displayed short REQ numbers and full UUIDs on native UUID and CHAR databases."""
    query = query.strip()
    if not query:
        return rows
    matches = Q(customer_name__icontains=query)
    reference = re.sub(r"[-\s]", "", re.sub(r"^req(?:[-\s]+)?", "", query, flags=re.I)).lower()
    if re.fullmatch(r"[0-9a-f]{1,32}", reference):
        rows = rows.alias(reference_hex=Replace(Lower(Cast("reference", CharField())), Value("-"), Value("")))
        matches |= Q(reference_hex__startswith=reference)
    return rows.filter(matches)


def review_actions(order):
    status = OrderRequest.Status
    actions = []
    if order.status == status.SUBMITTED:
        actions.append(("review", "Start review"))
    if order.status in (status.SUBMITTED, status.REVIEW):
        if order.kind == OrderRequest.Kind.ORDER and order.price_agreed_at:
            actions.append(("confirm", "Confirm order"))
        actions.append(("reject", "Reject request"))
    elif order.status == status.CONFIRMED:
        if order.preparation in ("", "prepared"):
            if order.method == OrderRequest.Method.PICKUP:
                actions.append(("ready", "Ready for pickup"))
            else:
                from apps.core.store_fulfillment import delivery_enabled
                if not delivery_enabled(order):
                    actions.append(("dispatch", "Out for delivery"))
        actions.append(("cancel", "Cancel order"))
    elif order.status == status.READY:
        if not order.handed_over_at:
            actions.append(("handover", "Confirm pickup"))
            actions.append(("cancel", "Cancel order"))
        if not order.preparation or order.handed_over_at:
            actions.append(("complete", "Mark completed"))
    elif order.status == status.DISPATCHED:
        from apps.core.store_fulfillment import delivery_enabled
        if not order.handed_over_at and not delivery_enabled(order):
            actions.append(("handover", "Confirm delivered"))
        if not order.preparation or order.handed_over_at:
            actions.append(("complete", "Mark completed"))
    return actions


def review(actor, scope, reference, *, operation, expected, note, request=None, delivery_dispatch=False):
    if len(note) > 500:
        raise ValidationError("Keep the review note within 500 characters.")
    order = get_object_or_404(seller_orders(scope).select_for_update(), reference=reference)
    if order.status != expected:
        raise ValidationError("Request status changed. Reopen the request.")
    if delivery_dispatch:
        if (operation != "dispatch" or order.status != "confirmed" or order.method != "delivery"
                or order.driver_id != actor.pk or order.preparation not in ("", "prepared")
                or order.handed_over_at or order.driver_started_at):
            raise ValidationError("Only the assigned driver can start a prepared delivery.")
    elif operation not in dict(review_actions(order)):
        raise ValidationError("This action is not available for the current request.")
    if operation == "handover":
        from .fulfillment import handover
        handover(order, actor, note, request)
        return order
    if operation in ("reject", "cancel") and not note.strip():
        raise ValidationError("Enter a reason for rejection or cancellation.")
    if operation == "confirm" and (
            (order.method == OrderRequest.Method.DELIVERY and not order.requested_date)
            or (order.requested_date and order.requested_date < timezone.localdate())):
        raise ValidationError("The requested fulfillment date is missing or in the past. Ask the buyer to submit a new order.")
    if operation in {"confirm", "ready", "dispatch"} and not order.sale_id:
        capacity.confirm_capacity(order)
    if operation == "complete" and order.fulfillment_warehouse_id and not order.sale_id:
        raise ValidationError("Post this order as a sale through POS before marking it completed.")
    payments.guard_transition(order, operation)
    if operation in {"cancel", "reject"}:
        if order.sale_id:
            raise ValidationError("A posted sale cannot be cancelled here.")
        capacity.release(order)
    status = {
        "review": OrderRequest.Status.REVIEW, "confirm": OrderRequest.Status.CONFIRMED,
        "ready": OrderRequest.Status.READY, "dispatch": OrderRequest.Status.DISPATCHED,
        "complete": OrderRequest.Status.COMPLETED, "reject": OrderRequest.Status.REJECTED,
        "cancel": OrderRequest.Status.CANCELLED,
    }[operation]
    old = order.status
    order.status = status
    if operation == "confirm":
        order.preparation = OrderRequest.Preparation.QUEUED
    if operation == "dispatch" and delivery_dispatch:
        order.delivery_proof_required = True
        order.driver_started_at = timezone.now()
    order.review_note = note.strip()
    order.reviewed_by = actor
    order.reviewed_at = timezone.now()
    order.save(update_fields=["status", "preparation", "delivery_proof_required", "driver_started_at", "review_note", "reviewed_by", "reviewed_at", "updated_at"])
    notice(order)
    audit.record(audit.Action.UPDATE, "commerce", request=request, user=actor, instance=order,
                 old={"status": old}, new={"status": status},
                 message="Assigned driver accepted and started delivery" if delivery_dispatch else "Online order request updated")
    return order


def cancel(actor, reference, expected, request=None):
    policy.buyer(actor)
    original = get_object_or_404(buyer_orders(actor), reference=reference)
    # Cancellation has no stock or financial effects and remains possible after plan revocation.
    with coordinated_runtime_transaction(original.business_id, (COMMERCE,)):
        order = get_object_or_404(buyer_orders(actor).select_for_update(), reference=reference)
        if order.status == OrderRequest.Status.CANCELLED:
            return order
        if order.status != expected or order.status not in (OrderRequest.Status.SUBMITTED, OrderRequest.Status.REVIEW):
            raise ValidationError("This request can no longer be cancelled. Reopen it.")
        payments.guard_transition(order, "cancel")
        capacity.release(order)
        old = order.status
        order.status = OrderRequest.Status.CANCELLED
        order.save(update_fields=["status", "updated_at"])
        notice(order)
        audit.record(audit.Action.UPDATE, "commerce", request=request, user=actor, instance=order,
                     old={"status": old}, new={"status": order.status}, message="Buyer cancelled online order request")
        return order
