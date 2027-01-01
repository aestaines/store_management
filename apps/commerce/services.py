"""Coordinated, tenant-scoped order-request services. No sale or stock mutation."""
from contextlib import contextmanager
from decimal import Decimal
import re
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.core.action_registry import COMMERCE
from apps.core.runtime_module_security import coordinated_runtime_transaction
from apps.core.notices import notify_business
from apps.customers import discovery_policy
from . import forms, policy
from .models import Cart, CartLine, OrderRequest, OrderLine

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
    if request_kind == OrderRequest.Kind.RFQ and item["trade"] is not None:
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


def cart_items(actor, storefront, cart):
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
                except ValidationError:
                    pass
                else:
                    item = discovery_policy.project(listing, trade)
                    item["step"] = "0.001" if unit.allow_decimal else "1"
        result.append({
            "line": line, "item": item,
            "prices": price_options(item, line.quantity) if item else [],
            "can_decrease": line.quantity > 1,
            "can_increase": line.quantity + 1 <= MAX_QUANTITY,
        })
    return result


def view_cart(actor, storefront):
    cart = cart_rows(actor, storefront).first()
    return (cart, cart_items(actor, storefront, cart)) if cart else (None, [])


def summarize_cart(lines):
    selected = [row for row in lines if row["line"].selected]
    available = [row for row in lines if row["item"]]
    unavailable = sum(not row["item"] for row in selected)
    summaries = []
    for kind in (OrderRequest.Kind.RFQ, OrderRequest.Kind.ORDER):
        prices = [price for row in selected for price in row["prices"] if price["kind"] == kind]
        invalid = sum(price["invalid"] for price in prices)
        pending = sum(price["price"] is None and not price["invalid"] for price in prices)
        known = [price["subtotal"] for price in prices if price["subtotal"] is not None]
        summaries.append({
            "kind": kind, "known_total": sum(known, Decimal("0.00")),
            "known_count": len(known), "pending_count": pending, "invalid_count": invalid,
            "unavailable_count": unavailable,
            "blocked": not selected or bool(unavailable or invalid or (kind == OrderRequest.Kind.ORDER and pending)),
        })
    return {
        "selected_count": len(selected), "total_count": len(lines), "available_count": len(available),
        "all_selected": bool(available) and len(selected) == len(available) and not unavailable,
        "summaries": summaries, "rfq_blocked": summaries[0]["blocked"],
    }


def change_cart(actor, storefront_id, *, listing_id, operation, raw_quantity, revision=None, selected=None):
    with buyer_transaction(actor, storefront_id) as (storefront, settings_row, connection):
        if operation not in {"add", "set", "remove", "increment", "decrement", "select", "select_all"}:
            raise ValidationError("Invalid cart operation.")
        if operation in {"select", "select_all"}:
            if selected not in ("0", "1"):
                raise ValidationError("Choose on or off for the cart selection.")
        elif selected is not None:
            raise ValidationError("Invalid cart selection.")
        cart = cart_rows(actor, storefront).select_for_update().first()
        if operation != "add" and (not cart or str(cart.revision) != revision):
            raise ValidationError("Your cart changed. Refresh and try again.")
        if operation == "remove":
            if not cart.lines.filter(listing_id=listing_id).delete()[0]:
                raise ValidationError("That item is not in your cart.")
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
                line = cart.lines.filter(listing_id=listing_id).first()
                if line is None:
                    raise ValidationError("That item is not in your cart.")
                if selected == "1" and line.pk not in eligible:
                    raise ValidationError("That item is no longer available.")
                line.selected = selected == "1"
                line.save(update_fields=["selected"])
            rotate(cart)
            return cart.lines.count()
        listing = get_object_or_404(discovery_policy.listings(storefront), pk=listing_id)
        unit = listing.variant.product.unit_for_sale
        if not cart:
            cart = Cart.objects.create(buyer=actor, storefront=storefront, branch_id=storefront.branch_id)
        current = cart.lines.filter(listing=listing).first()
        if operation in {"increment", "decrement"}:
            if current is None:
                raise ValidationError("That item is not in your cart.")
            delta = Decimal("1") if operation == "increment" else Decimal("-1")
            qty = valid_quantity(current.quantity + delta, unit)
        else:
            qty = quantity(raw_quantity, unit)
        if current:
            if current.selling_unit_id != unit.pk:
                raise ValidationError("The selling unit changed. Remove this item and add it again.")
            if operation == "add":
                qty = valid_quantity(current.quantity + qty, unit)
            current.quantity = qty
            current.save(update_fields=["quantity"])
        elif operation != "add":
            raise ValidationError("That item is not in your cart.")
        else:
            if cart.lines.count() >= MAX_LINES:
                raise ValidationError("A request can contain at most 100 different products.")
            CartLine.objects.create(cart=cart, listing=listing, quantity=qty, selling_unit_id=unit.pk)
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
        form = forms.SubmitForm(data, settings_row=settings_row)
        if not form.is_valid():
            raise ValidationError(" ".join(str(error) for errors in form.errors.values() for error in errors))
        values = form.cleaned_data
        cart = cart_rows(actor, storefront).select_for_update().first()
        if not cart or cart.revision != token:
            raise ValidationError("Your cart changed. Reopen it before submitting.")
        lines = list(cart.lines.filter(selected=True).order_by("pk"))
        if not 1 <= len(lines) <= MAX_LINES:
            raise ValidationError("Select at least one product and at most 100 product lines.")
        listings = {row.pk: row for row in discovery_policy.listings(storefront).filter(
            pk__in=[line.listing_id for line in lines])}
        trade = discovery_policy.approved_trade(actor, storefront)
        snapshots = []
        for line in lines:
            listing = listings.get(line.listing_id)
            if not listing:
                raise ValidationError("A selected item is no longer published. Switch it off or remove it before submitting.")
            variant = listing.variant
            unit = variant.product.unit_for_sale
            if unit.pk != line.selling_unit_id:
                raise ValidationError("A selected selling unit changed. Switch it off or remove the affected item and add it again.")
            qty = valid_quantity(line.quantity, unit)
            item = discovery_policy.project(listing, trade)
            price, kind = reference_price(item, values["kind"])
            if values["kind"] == OrderRequest.Kind.ORDER and price is None:
                raise ValidationError("Selected price-on-request or trade-only items require a quotation request.")
            if price is not None and price < 0:
                raise ValidationError("An item has an invalid price. Contact the seller.")
            snapshots.append(dict(variant=variant, name=item["name"], unit=item["unit"], quantity=qty,
                                  reference_price=price, price_kind=kind))
        order = OrderRequest.objects.create(
            submission_key=token, buyer=actor, storefront=storefront, business_id=storefront.business_id,
            branch_id=storefront.branch_id, relationship=connection, customer=connection.customer,
            storefront_name=storefront.display_name, branch_name=storefront.branch.name[:150],
            customer_name=connection.customer.name[:150], currency=storefront.branch.currency_symbol,
            kind=values["kind"], method=values["method"], requested_date=values["requested_date"],
            contact=values["contact"], address=values["address"], note=values["note"],
        )
        OrderLine.objects.bulk_create([OrderLine(order=order, **item) for item in snapshots])
        cart.lines.filter(pk__in=[line.pk for line in lines]).delete()
        rotate(cart)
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


def review(actor, scope, reference, *, operation, expected, note, request=None):
    if len(note) > 500:
        raise ValidationError("Keep the review note within 500 characters.")
    order = get_object_or_404(seller_orders(scope).select_for_update(), reference=reference)
    if order.status != expected or order.status not in (OrderRequest.Status.SUBMITTED, OrderRequest.Status.REVIEW):
        raise ValidationError("Request status changed. Reopen the request.")
    if operation == "review" and order.status == OrderRequest.Status.SUBMITTED:
        status = OrderRequest.Status.REVIEW
    elif operation == "reject" and note.strip():
        status = OrderRequest.Status.REJECTED
    else:
        raise ValidationError("Choose a valid review action; rejection requires a reason.")
    old = order.status
    order.status = status
    order.review_note = note.strip()
    order.reviewed_by = actor
    order.reviewed_at = timezone.now()
    order.save(update_fields=["status", "review_note", "reviewed_by", "reviewed_at", "updated_at"])
    audit.record(audit.Action.UPDATE, "commerce", request=request, user=actor, instance=order,
                 old={"status": old}, new={"status": status}, message="Online order request reviewed")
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
        old = order.status
        order.status = OrderRequest.Status.CANCELLED
        order.save(update_fields=["status", "updated_at"])
        audit.record(audit.Action.UPDATE, "commerce", request=request, user=actor, instance=order,
                     old={"status": old}, new={"status": order.status}, message="Buyer cancelled online order request")
        return order
